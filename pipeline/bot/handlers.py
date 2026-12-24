import asyncio
import logging
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from pipeline import db
from pipeline.analyzer import JobAnalysis
from pipeline.bot.cards import (alert_text, applied_reply, approval_card, details_text, job_card, lead_message,
                                leads_summary, questions_waiting, tailored_caption, tailoring_started)
from pipeline.check import OPEN, current_batch, run_check, scored
from pipeline.master import evidence_ids, load_master
from pipeline.onboarding import first_unanswered
from pipeline.outreach import LEAD_TIMEOUT, find_leads
from pipeline.rank import ScoredJob, fingerprint, green_flags
from pipeline.settings import Config, Env
from pipeline.startups import find_startups
from pipeline.sources.job import Job
from pipeline.tailor import AlreadyTailoring, DailyCapReached, Waiting, folder, folder_name, tailor

MESSAGE_LIMIT = 4000  # Telegram message limit


def open_button(url: str) -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton("Open posting", url=url)]


def card_buttons(item: ScoredJob) -> InlineKeyboardMarkup:
    key = db.job_key(fingerprint(item.job))
    return InlineKeyboardMarkup([
        open_button(item.job.url),
        [InlineKeyboardButton("Tailor", callback_data=f"tailor:{key}"),
         InlineKeyboardButton("Skip", callback_data=f"skip:{key}"),
         InlineKeyboardButton("Details", callback_data=f"details:{key}")],
        [InlineKeyboardButton("I applied", callback_data=f"applied:{key}"),
         InlineKeyboardButton("Find leads", callback_data=f"leads:{key}")],
    ])


async def send_next(bot: Bot, env: Env, config: Config, announce_goal: bool = True) -> None:
    """Send the next card of the current batch."""
    chat_id, now = env.telegram_user_id, datetime.now(timezone.utc)
    with closing(db.connect()) as conn:
        batch = current_batch(conn, env.telegram_user_id, config, now)
        open_rows = [row for row in batch.rows if row.status in OPEN]
        if any(row.card for row in open_rows):
            return
        if not open_rows:
            if batch.goal_met:
                if announce_goal:
                    await bot.send_message(chat_id, "Goal reached for today. The web can show the next 10 anyway.")
            else:
                await bot.send_message(chat_id, "No more cards. Send /run to check for new jobs.")
            return
        preferences = db.load_preferences(conn, env.telegram_user_id)
        valid_ids = evidence_ids(load_master())
        today = now.astimezone(ZoneInfo(config.schedule.timezone)).date()
        for item in scored([row for row in open_rows if row.card is None], config, now):
            try:
                message = await bot.send_message(chat_id, job_card(item, preferences, valid_ids, today),
                                                 parse_mode=ParseMode.HTML, reply_markup=card_buttons(item),
                                                 disable_web_page_preview=True)
            except TelegramError as error:
                logging.error("Card not sent: %s", type(error).__name__)
                continue
            db.set_card(conn, env.telegram_user_id, fingerprint(item.job), message.message_id)
            return


async def close_card(bot: Bot, chat_id: int, message_id: int, label: str, url: str) -> None:
    """Remove a card's buttons after a web action and show the result."""
    try:
        await bot.edit_message_reply_markup(chat_id, message_id, reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(label, url=url)]]))
    except TelegramError as error:
        logging.error("Card not updated: %s", type(error).__name__)


async def run_command(update: Update, context: ContextTypes.DEFAULT_TYPE, env: Env, config: Config) -> None:
    with closing(db.connect()) as conn:
        prefs = db.load_preferences(conn, env.telegram_user_id)
    if prefs is None or first_unanswered(prefs) is not None:
        await update.message.reply_text("Finish your setup on the web first, then send /run.")
        return
    if context.bot_data.get("checking"):
        await update.message.reply_text("A check is already running. Cards will follow when it finishes.")
        return
    context.bot_data["checking"] = True
    await update.message.reply_text("Checking for jobs. This takes a few minutes.")
    try:
        with closing(db.connect()) as conn:
            ranked = await run_check(conn, env, config, env.telegram_user_id)
    except Exception as error:
        await update.message.reply_text(f"The check stopped ({type(error).__name__}). Try /run again later.")
        return
    finally:
        context.bot_data["checking"] = False
    if not ranked:
        await update.message.reply_text("No matching jobs right now. Try /run again later.")
        return
    with closing(db.connect()) as conn:
        _, rows = db.latest_batch(conn, env.telegram_user_id)
        for row in rows:
            if row.status in OPEN and row.card:
                db.set_card(conn, env.telegram_user_id, row.fingerprint, None)
    await update.message.reply_text(f"{len(ranked)} jobs ranked. Your batch of 10 is on the web too; "
                                    "Skip or I applied here brings the next card.")
    await send_next(context.bot, env, config)


ALERT_HOURS = 48


def alert_term(preferences: db.Preferences, today: date) -> str:
    """Pick the work term to flag."""
    if preferences.start_term and preferences.start_term[-4:].isdigit():
        return preferences.start_term
    return f"Summer {today.year + 1 if today.month >= 9 else today.year}"


def fresh_posting(job: Job, now: datetime) -> bool:
    if job.posted_at is None:
        return False
    posted = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
    return now - posted <= timedelta(hours=ALERT_HOURS)


async def send_alerts(bot: Bot, env: Env, config: Config, preferences: db.Preferences,
                      items: list[ScoredJob]) -> None:
    """Send green-flag jobs right away and add them to the batch."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo(config.schedule.timezone)).date()
    term, valid_ids = alert_term(preferences, today), evidence_ids(load_master())
    for item in items:
        flags = green_flags(item, term)
        if not flags or not fresh_posting(item.job, now):
            continue
        try:
            message = await bot.send_message(env.telegram_user_id,
                                             alert_text(item, flags, preferences, valid_ids, today),
                                             parse_mode=ParseMode.HTML, reply_markup=card_buttons(item),
                                             disable_web_page_preview=True)
        except TelegramError as error:
            logging.error("Alert not sent: %s", type(error).__name__)
            continue
        key = fingerprint(item.job)
        with closing(db.connect()) as conn:
            db.add_to_batch(conn, env.telegram_user_id, key, message.message_id)
            db.log_event(conn, env.telegram_user_id, "manager", "completed",
                         f"Alerted you to {item.job.title} at {item.job.company}: {', '.join(flags)}",
                         target=f"job-{db.job_key(key)}", fingerprint=key)


async def scheduled_check(context: ContextTypes.DEFAULT_TYPE, env: Env, config: Config, quick: bool) -> None:
    """Run the quick poll or a full check."""
    if context.bot_data.get("checking"):
        return
    with closing(db.connect()) as conn:
        prefs = db.load_preferences(conn, env.telegram_user_id)
    if prefs is None or first_unanswered(prefs) is not None:
        return
    context.bot_data["checking"] = True
    since = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    try:
        with closing(db.connect()) as conn:
            etags = db.load_etags(conn) if quick else {}
            ranked = await run_check(conn, env, config, env.telegram_user_id, quick, etags)
            db.save_etags(conn, etags)
            fresh = db.analyzed_since(conn, env.telegram_user_id, since)
    except Exception as error:
        logging.error("Scheduled check stopped: %s", type(error).__name__)
        return
    finally:
        context.bot_data["checking"] = False
    await send_alerts(context.bot, env, config, prefs, [item for item in ranked if fingerprint(item.job) in fresh])
    if not quick:
        await send_next(context.bot, env, config)


async def scheduled_startups(context: ContextTypes.DEFAULT_TYPE, env: Env, config: Config) -> None:
    """Find founders and drafts for new startups."""
    if context.bot_data.get("startups"):
        return
    with closing(db.connect()) as conn:
        prefs = db.load_preferences(conn, env.telegram_user_id)
    if prefs is None or first_unanswered(prefs) is not None:
        return
    context.bot_data["startups"] = True
    try:
        with closing(db.connect()) as conn:
            saved = await find_startups(conn, env, load_master(), prefs, env.telegram_user_id,
                                        config.caps.startups_per_day)
    except Exception as error:
        logging.error("Startup search stopped: %s", type(error).__name__)
        return
    finally:
        context.bot_data["startups"] = False
    if saved:
        await context.bot.send_message(env.telegram_user_id, f"Found founders at {len(saved)} startups: "
                                       f"{', '.join(saved)}. Their drafts are on the Startups page.")


async def mark_card(message: Message, label: str, url: str) -> None:
    await message.edit_text(f"{message.text_html}\n\n<i>{label}</i>", parse_mode=ParseMode.HTML,
                            reply_markup=InlineKeyboardMarkup([open_button(url)]),
                            disable_web_page_preview=True)


def chunks(text: str) -> list[str]:
    """Split text into pieces under Telegram's message limit."""
    out, chunk = [], ""
    for block in text.split("\n\n"):
        if chunk and len(chunk) + len(block) + 2 > MESSAGE_LIMIT:
            out.append(chunk)
            chunk = ""
        chunk = f"{chunk}\n\n{block}" if chunk else block
    return out + [chunk] if chunk else out


async def send_long(message: Message, text: str) -> None:
    chunk = ""
    for block in text.split("\n\n"):
        if chunk and len(chunk) + len(block) + 2 > MESSAGE_LIMIT:
            await message.reply_text(chunk, parse_mode=ParseMode.HTML)
            chunk = ""
        chunk = f"{chunk}\n\n{block}" if chunk else block
    if chunk:
        await message.reply_text(chunk, parse_mode=ParseMode.HTML)


async def deliver(bot: Bot, chat_id: int, env: Env, key: str, job_fingerprint: str, job: Job,
                  result: Waiting | object) -> None:
    """Send a run's result to Telegram: questions waiting, or the PDF."""
    if isinstance(result, Waiting):
        await bot.send_message(chat_id, questions_waiting(job, len(result.questions), key))
        return
    with result.pdf.open("rb") as pdf:
        await bot.send_document(chat_id, pdf, filename=f"{folder_name(job_fingerprint)}.pdf",
                                caption=tailored_caption(job, result.rounds))
    await bot.send_message(chat_id, approval_card(job), reply_markup=InlineKeyboardMarkup([[
        InlineKeyboardButton("Approve", callback_data=f"ok:{key}"),
        InlineKeyboardButton("Rewrite", callback_data=f"redo:{key}")]]))


async def tailor_and_reply(context: ContextTypes.DEFAULT_TYPE, message: Message, env: Env, config: Config,
                           key: str, job_fingerprint: str, job: Job) -> None:
    result = None
    try:
        with closing(db.connect()) as conn:  # new connection: the tap's one is closed
            result = await tailor(conn, env, config, load_master(), env.telegram_user_id, job_fingerprint,
                                  ZoneInfo(config.schedule.timezone))
    except DailyCapReached:
        await message.reply_text(f"{config.caps.tailored_per_day} resumes tailored today. Try again tomorrow.")
    except AlreadyTailoring as busy:
        await message.reply_text(f"This job is {busy} (started from the phone or the web).")
    except Exception as error:
        await message.reply_text(f"Tailoring stopped ({type(error).__name__}). Try again later.")
    else:
        await deliver(context.bot, message.chat_id, env, key, job_fingerprint, job, result)
    finally:
        context.bot_data.get("tailoring", set()).discard(job_fingerprint)
    finding = context.bot_data.setdefault("finding", set())
    if result is None or isinstance(result, Waiting) or job_fingerprint in finding:
        return
    with closing(db.connect()) as conn:
        if db.lead_names(conn, env.telegram_user_id, job_fingerprint):
            return
    finding.add(job_fingerprint)
    await leads_and_reply(context, message, env, job_fingerprint, job, each=False)


async def leads_and_reply(context: ContextTypes.DEFAULT_TYPE, message: Message, env: Env, job_fingerprint: str,
                          job: Job, each: bool = True) -> None:
    try:
        with closing(db.connect()) as conn:
            leads = await asyncio.wait_for(
                find_leads(conn, env, load_master(), env.telegram_user_id, job_fingerprint, job), LEAD_TIMEOUT)
    except TimeoutError:
        await message.reply_text(f"Stopped looking for people at {job.company} after {LEAD_TIMEOUT // 60} minutes. "
                                 "Anyone found so far is on the Outreach page.")
        return
    except Exception as error:
        await message.reply_text(f"The lead search stopped ({type(error).__name__}). Try again later.")
        return
    finally:
        context.bot_data.get("finding", set()).discard(job_fingerprint)
    if each:
        for lead in leads:
            await message.reply_text(lead_message(lead), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    await message.reply_text(leads_summary(job.company, len(leads)))


async def button(update: Update, context: ContextTypes.DEFAULT_TYPE, env: Env, config: Config) -> None:
    query = update.callback_query
    if query.from_user.id != env.telegram_user_id:
        return
    parts = query.data.split(":")
    action, key = parts[0], parts[1]
    with closing(db.connect()) as conn:
        found = db.find_job(conn, env.telegram_user_id, key)
        if found is None:
            await query.answer("This job is no longer stored.", show_alert=True)
            return
        job_fingerprint, job, analysis, status = found
        if action == "ok":  # store the exact approved file
            pdf = folder(env, job_fingerprint) / "resume.pdf"
            if not pdf.exists():
                await query.answer("No finished resume found for this job.", show_alert=True)
                return
            db.save_document(conn, env.telegram_user_id, pdf)
            db.log_event(conn, env.telegram_user_id, "you", "completed",
                         f"Approved the resume for {job.title} at {job.company}", fingerprint=job_fingerprint)
            await query.answer("Approved")
            await query.message.edit_text(f"{query.message.text_html}\n\n<i>Approved ✓</i>",
                                          parse_mode=ParseMode.HTML)
        elif action in ("tailor", "redo"):
            running = context.bot_data.setdefault("tailoring", set())
            if job_fingerprint in running:
                await query.answer("Already tailoring this one.")
                return
            running.add(job_fingerprint)
            await query.answer()
            await query.message.reply_text(tailoring_started(job))
            # run in the background so the bot stays responsive
            context.application.create_task(
                tailor_and_reply(context, query.message, env, config, key, job_fingerprint, job))
        elif action == "leads":
            finding = context.bot_data.setdefault("finding", set())
            if job_fingerprint in finding:
                await query.answer("Already looking.")
                return
            finding.add(job_fingerprint)
            await query.answer()
            await query.message.reply_text(f"Looking for people at {job.company}. This takes a minute or two.")
            context.application.create_task(leads_and_reply(context, query.message, env, job_fingerprint, job))
        elif action == "details":
            await query.answer()
            await send_long(query.message, details_text(job, JobAnalysis.model_validate(analysis)))
        elif status in ("skipped", "applied"):
            await query.answer(f"Already {status}.")
        elif action == "skip":
            db.set_job_status(conn, env.telegram_user_id, job_fingerprint, "skipped")
            if waiting := db.waiting_run(conn, env.telegram_user_id, job_fingerprint):
                db.finish_run(conn, waiting[0])
            db.log_event(conn, env.telegram_user_id, "you", "completed", f"Skipped {job.title} at {job.company}",
                         target=f"job-{key}", fingerprint=job_fingerprint)
            await query.answer("Skipped")
            await mark_card(query.message, "Skipped", job.url)
            await send_next(context.bot, env, config)
        elif action == "applied":
            db.save_application(conn, env.telegram_user_id, job_fingerprint, job)
            pdf = folder(env, job_fingerprint) / "resume.pdf"
            if pdf.exists():
                db.save_document(conn, env.telegram_user_id, pdf)
            if waiting := db.waiting_run(conn, env.telegram_user_id, job_fingerprint):
                db.finish_run(conn, waiting[0])
            db.log_event(conn, env.telegram_user_id, "you", "completed", f"Applied to {job.title} at {job.company}",
                         target=f"job-{key}", fingerprint=job_fingerprint)
            applied = db.applied_today(conn, env.telegram_user_id, ZoneInfo(config.schedule.timezone))
            prefs = db.load_preferences(conn, env.telegram_user_id)
            await query.answer()
            await mark_card(query.message, "✅ Applied", job.url)
            await query.message.reply_text(applied_reply(applied, prefs.daily_goal or 0))
            await send_next(context.bot, env, config, announce_goal=False)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logging.error("Bot error: %s", type(context.error).__name__)
