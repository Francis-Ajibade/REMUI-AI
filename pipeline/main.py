import logging
import sys
from contextlib import closing
from functools import partial
from zoneinfo import ZoneInfo

import yaml
from pydantic import ValidationError
from telegram import Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          filters)

from pipeline import db
from pipeline.bot.handlers import button, on_error, run_command, scheduled_check, scheduled_startups
from pipeline.onboarding import first_unanswered
from pipeline.settings import Config, Env, load_config

WALKTHROUGH_URL = "http://localhost:5173"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def describe(error: ValidationError) -> list[str]:
    lines = []
    for problem in error.errors():
        where = " → ".join(str(part) for part in problem["loc"])
        lines.append(f"  {where}: {problem['msg']}")
    return lines


def load_settings() -> tuple[Env, Config]:
    try:
        env = Env()
    except ValidationError as error:
        sys.exit("\n".join(["Remui can't start: .env has a problem.", *describe(error),
                            "Fix .env and start again."]))
    try:
        config = load_config()
    except FileNotFoundError:
        sys.exit("Remui can't start: config.yaml not found. Start the bot from the project folder.")
    except yaml.YAMLError as error:
        sys.exit(f"Remui can't start: config.yaml isn't valid YAML.\n  {error}")
    except ValidationError as error:
        sys.exit("\n".join([f"Remui can't start: config.yaml has {error.error_count()} problem(s).",
                            *describe(error), "Fix config.yaml and start again."]))
    return env, config


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with closing(db.connect()) as conn:
        prefs = db.load_preferences(conn, update.effective_user.id)
    if prefs is None or first_unanswered(prefs) is not None:
        await update.message.reply_text(
            "Welcome to Pipeline. Before I can send you job cards, finish your setup "
            f"on the web. Open this on your Mac:\n{WALKTHROUGH_URL}\n\n"
            "It takes about two minutes, and I'll message you here as soon as you're done."
        )
        return
    await update.message.reply_text("You're all set up. Job cards will show up here.")


def main() -> None:
    env, config = load_settings()
    only_me = filters.User(user_id=env.telegram_user_id)

    app = Application.builder().token(env.telegram_bot_token.get_secret_value()).build()
    app.add_handler(CommandHandler("start", start, filters=only_me))
    app.add_handler(CommandHandler("run", partial(run_command, env=env, config=config),
                                   filters=only_me, block=False))
    app.add_handler(CallbackQueryHandler(partial(button, env=env, config=config)))
    app.add_error_handler(on_error)

    schedule = config.schedule
    app.job_queue.run_repeating(partial(scheduled_check, env=env, config=config, quick=True),
                                interval=schedule.poll_minutes * 60, first=30, name="poll")
    for at in schedule.checks:
        app.job_queue.run_daily(partial(scheduled_check, env=env, config=config, quick=False),
                                time=at.replace(tzinfo=ZoneInfo(schedule.timezone)), name=f"check {at:%H:%M}")
    app.job_queue.run_daily(partial(scheduled_startups, env=env, config=config),
                            time=schedule.startup_search.replace(tzinfo=ZoneInfo(schedule.timezone)),
                            name="startups")

    logging.info("Bot started with %d watchlist companies, polling every %d minutes",
                 len(config.watchlist), schedule.poll_minutes)
    app.run_polling()


if __name__ == "__main__":
    main()
