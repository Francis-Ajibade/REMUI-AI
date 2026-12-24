import { useEffect, useRef, useState } from "react";
import Landing from "./Landing";
import { AppShell, HomePage } from "./Home";
import type { AppPage } from "./Home";
import { Watch } from "./Watch";
import { ApplicationsPage } from "./ApplicationsPage";
import { OutreachPage } from "./OutreachPage";
import { StartupsPage } from "./StartupsPage";
import { DemandPage } from "./DemandPage";
import { CompaniesPage } from "./CompaniesPage";
import { GhostLayer } from "./GhostLayer";
import { ResumePage } from "./ResumePage";
import Settings from "./Settings";
import Jobs from "./Jobs";
import StagePage, { ProfilePanel } from "./StagePage";
import type { PlaceSearchResult } from "./StagePage";
import { PRESET_PLACES, REMOTE_CHOICE } from "./places";
import type { Coordinates } from "./places";
import type { Activity, Answer, Applications, JobDetail, JobRow, Place, Preferences, Progress, Question, Setup } from "./types";
import {
  AlertIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckIcon,
  CursorIcon,
  SendIcon,
} from "./icons";
import { API_URL } from "./config";

const SERVER_DOWN =
  "Couldn't reach the Remui server. Make sure it's running on your Mac, then try again.";

async function loadWalkthrough() {
  try {
    const setupResponse = await fetch(API_URL + "/onboarding/questions");
    const progressResponse = await fetch(API_URL + "/onboarding/progress");
    const setup: Setup = await setupResponse.json();
    const progress: Progress = await progressResponse.json();
    return { setup, progress };
  } catch {
    return null;
  }
}

async function saveAnswer(answer: Answer) {
  try {
    const response = await fetch(API_URL + "/onboarding/answer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(answer),
    });
    if (response.ok) {
      return null;
    }
    const body = await response.json();
    if (typeof body.detail?.message === "string") {
      return body.detail.message;
    }
    return "Something unexpected went wrong on our side. Reload the page and try again.";
  } catch {
    return SERVER_DOWN;
  }
}

async function finishWalkthrough() {
  try {
    const response = await fetch(API_URL + "/onboarding/finish", { method: "POST" });
    const body = await response.json();
    if (response.ok) {
      return { error: null, field: null, telegramSent: body.telegram_sent };
    }
    return { error: body.detail.message, field: body.detail.field, telegramSent: false };
  } catch {
    return { error: SERVER_DOWN, field: null, telegramSent: false };
  }
}

async function loadJobs(): Promise<JobRow[] | null> {
  try {
    const response = await fetch(API_URL + "/jobs");
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function loadActivity(): Promise<Activity | null> {
  try {
    const response = await fetch(API_URL + "/activity");
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function loadJobDetail(key: string): Promise<JobDetail | null> {
  try {
    const response = await fetch(API_URL + "/jobs/" + encodeURIComponent(key));
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function loadApplications(): Promise<Applications | null> {
  try {
    const response = await fetch(API_URL + "/applications");
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function searchPlaces(text: string): Promise<PlaceSearchResult> {
  try {
    const response = await fetch(API_URL + "/places?q=" + encodeURIComponent(text));
    const body = await response.json();
    if (response.ok) {
      return { places: body as Place[], error: null };
    }
    return { places: [], error: body.detail?.message ?? "Place search isn't available right now." };
  } catch {
    return { places: [], error: SERVER_DOWN };
  }
}

async function locatePlaces(labels: string[]): Promise<Record<string, Coordinates>> {
  const found: Record<string, Coordinates> = {};
  for (const label of labels) {
    if (PRESET_PLACES[label] || label === REMOTE_CHOICE) {
      continue;
    }
    const result = await searchPlaces(label);
    const match = result.places.find((place) => place.label === label) ?? result.places[0];
    if (match) {
      found[label] = { lat: match.lat, lon: match.lon };
    }
  }
  return found;
}

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function wait(milliseconds: number) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function savedValues(preferences: Preferences, question: Question): string[] {
  const value = preferences[question.field];
  if (value === null) {
    return [];
  }
  return Array.isArray(value) ? value : [String(value)];
}

function savedAnswers(setup: Setup, preferences: Preferences): Record<string, string[]> {
  const saved: Record<string, string[]> = {};
  for (const question of setup.questions) {
    const raw = savedValues(preferences, question);
    saved[question.field] = question.pattern ? raw : raw.filter((value) => question.options.includes(value));
  }
  return saved;
}

type Status = "loading" | "server_down" | "welcome" | "walkthrough" | "done";
type Cursor = { x: number; y: number; clicking: boolean };

function Walkthrough({ onHome }: { onHome: () => void }) {
  const [status, setStatus] = useState<Status>("loading");
  const [setup, setSetup] = useState<Setup>({ stages: [], questions: [] });
  const [answers, setAnswers] = useState<Record<string, string[]>>({});
  const [stageIndex, setStageIndex] = useState(0);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [coordinates, setCoordinates] = useState<Record<string, Coordinates>>({});
  const [saving, setSaving] = useState(false);
  const [replaying, setReplaying] = useState(false);
  const [cursor, setCursor] = useState<Cursor | null>(null);
  const [telegramSent, setTelegramSent] = useState(false);
  const skip = useRef(false);

  function setPageAnswer(field: string, values: string[]) {
    setAnswers((previous) => ({ ...previous, [field]: values }));
  }

  function rememberPlace(place: Place) {
    setCoordinates((previous) => ({ ...previous, [place.label]: { lat: place.lat, lon: place.lon } }));
  }

  async function locateSavedPlaces(labels: string[]) {
    const found = await locatePlaces(labels);
    setCoordinates((previous) => ({ ...previous, ...found }));
  }

  async function moveCursor(selector: string) {
    const element = document.querySelector(selector);
    if (!element) {
      return;
    }
    element.scrollIntoView({ block: "center", behavior: reduceMotion ? "auto" : "smooth" });
    await wait(250);
    const box = element.getBoundingClientRect();
    const x = box.left + Math.min(box.width / 2, 40);
    const y = box.top + box.height / 2;
    setCursor({ x, y, clicking: false });
    await wait(500);
    setCursor({ x, y, clicking: true });
    await wait(120);
    setCursor({ x, y, clicking: false });
  }

  async function replay(
    questions: Question[],
    saved: Record<string, string[]>,
    stopIndex: number,
    isCancelled: () => boolean,
  ) {
    const stopped = () => isCancelled() || skip.current;

    for (let index = 0; index < stopIndex; index++) {
      if (stopped()) {
        return;
      }
      const question = questions[index];
      const values = saved[question.field];
      setStageIndex(question.stage - 1);
      if (values.length === 0) {
        continue;
      }
      setPageAnswer(question.field, []);
      await wait(350);

      const scope = `[data-field="${question.field}"]`;
      let current: string[] = [];
      for (const value of values) {
        if (stopped()) {
          return;
        }
        if (question.options.includes(value)) {
          await moveCursor(`${scope} [data-option="${CSS.escape(value)}"]`);
          const next = [...current, value];
          current = next;
          setPageAnswer(question.field, next);
          await wait(150);
        } else {
          await moveCursor(`${scope} [data-entry]`);
          for (let length = 1; length <= value.length; length++) {
            if (stopped()) {
              return;
            }
            const partial = [...current, value.slice(0, length)];
            setPageAnswer(question.field, partial);
            await wait(40);
          }
          current = [...current, value];
        }
      }
      await wait(300);
    }
  }

  useEffect(() => {
    let cancelled = false;

    async function begin() {
      const data = await loadWalkthrough();
      if (cancelled) {
        return;
      }
      if (data === null) {
        setStatus("server_down");
        return;
      }

      const { setup: loaded, progress } = data;
      const questions = loaded.questions;
      const saved: Record<string, string[]> = {};
      const starting: Record<string, string[]> = {};
      let stopHasSavedAnswer = false;
      for (const question of questions) {
        const raw = savedValues(progress.preferences, question);
        if (question.field === progress.next_field) {
          stopHasSavedAnswer = raw.length > 0;
        }
        const stillValid = question.pattern ? raw : raw.filter((value) => question.options.includes(value));
        saved[question.field] = stillValid;
        starting[question.field] = stillValid.length > 0 ? stillValid : question.suggested;
      }

      let stopIndex = questions.findIndex((question) => question.field === progress.next_field);
      if (stopIndex === -1) {
        stopIndex = questions.length;
      }
      const stopStage =
        stopIndex < questions.length ? questions[stopIndex].stage - 1 : loaded.stages.length - 1;
      const stopField = stopIndex < questions.length ? questions[stopIndex].field : null;

      setSetup(loaded);
      setAnswers(starting);
      locateSavedPlaces(saved.locations ?? []);

      const nothingSaved = questions.every((question) => saved[question.field].length === 0);
      if (nothingSaved) {
        setStageIndex(0);
        setStatus("welcome");
        return;
      }
      setStatus("walkthrough");

      if (stopIndex > 0 && !reduceMotion) {
        setReplaying(true);
        await replay(questions, saved, stopIndex, () => cancelled);
        if (cancelled) {
          return;
        }
        setReplaying(false);
        setCursor(null);
      }

      setAnswers(starting);
      setStageIndex(stopStage);
      if (stopField && stopHasSavedAnswer && progress.message) {
        setErrors({ [stopField]: progress.message });
      }
      window.scrollTo({ top: 0 });
    }

    begin();
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleContinue(drafts: Record<string, string>) {
    const stage = setup.stages[stageIndex];
    const stageQuestions = setup.questions.filter((question) => question.stage === stage.number);
    const finalValues: Record<string, string[]> = {};
    for (const question of stageQuestions) {
      const values = answers[question.field] ?? [];
      const draft = (drafts[question.field] ?? "").trim();
      const addDraft = draft && question.field !== "locations" && !values.includes(draft);
      finalValues[question.field] = addDraft ? [...values, draft] : values;
    }
    setAnswers((previous) => ({ ...previous, ...finalValues }));
    setSaving(true);
    setErrors({});

    const found: Record<string, string> = {};
    for (const question of stageQuestions) {
      const message = await saveAnswer({ field: question.field, values: finalValues[question.field] });
      if (message) {
        found[question.field] = message;
      }
    }
    if (Object.keys(found).length > 0) {
      setErrors(found);
      setSaving(false);
      return;
    }

    if (stageIndex < setup.stages.length - 1) {
      setStageIndex(stageIndex + 1);
      setSaving(false);
      window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
      return;
    }

    const result = await finishWalkthrough();
    setSaving(false);
    if (result.error) {
      const question = setup.questions.find((q) => q.field === result.field);
      if (question) {
        setStageIndex(question.stage - 1);
        setErrors({ [question.field]: result.error });
      } else {
        setErrors({ daily_goal: result.error });
      }
      return;
    }
    setTelegramSent(result.telegramSent);
    setStatus("done");
    window.scrollTo({ top: 0 });
  }

  function handleBack() {
    setErrors({});
    setStageIndex(stageIndex - 1);
    window.scrollTo({ top: 0 });
  }

  if (status === "loading") {
    return (
      <main className="setup center-screen">
        <div className="setup-card">
          <div className="wordmark">
            Remui <span>AI</span>
          </div>
          <p className="question-subtitle">Loading your setup</p>
        </div>
      </main>
    );
  }

  if (status === "server_down") {
    return (
      <main className="setup center-screen">
        <div className="setup-card">
          <span className="status-icon warning">
            <AlertIcon size={30} />
          </span>
          <h1 className="question-title">We can't reach Remui right now</h1>
          <p className="question-subtitle">{SERVER_DOWN}</p>
          <div className="setup-footer" style={{ justifyContent: "center" }}>
            <button type="button" className="primary-button" onClick={() => window.location.reload()}>
              Try again
              <ArrowRightIcon />
            </button>
          </div>
        </div>
      </main>
    );
  }

  if (status === "welcome") {
    return (
      <main className="setup">
        <button type="button" className="back-link" onClick={onHome}>
          <ArrowLeftIcon size={16} /> Home
        </button>
        <div className="setup-card">
          <div className="wordmark">
            Remui <span>AI</span>
          </div>
          <hr className="brand-rule" />
          <h1 className="question-title">Let's build your career assistant.</h1>
          <p className="question-subtitle">
            A few preferences help Remui find opportunities that fit your goals. It takes about two
            minutes.
          </p>
          <ol className="welcome-stages">
            {setup.stages.map((stage) => (
              <li key={stage.number}>
                <span className="welcome-number">{stage.number}</span>
                <div>
                  <strong>{stage.title}</strong>
                  <span>{stage.description}</span>
                </div>
              </li>
            ))}
          </ol>
          <p className="welcome-note">
            You don't need everything figured out. You can refine your preferences anytime.
          </p>
          <div className="setup-footer" style={{ justifyContent: "center" }}>
            <button type="button" className="primary-button" onClick={() => setStatus("walkthrough")}>
              Configure my Remui AI
              <ArrowRightIcon />
            </button>
          </div>
        </div>
      </main>
    );
  }

  if (status === "done") {
    return (
      <main className="setup">
        <div className="done-layout">
          <div className="done-main">
            <span className={telegramSent ? "status-icon" : "status-icon warning"}>
              {telegramSent ? <CheckIcon size={30} /> : <AlertIcon size={30} />}
            </span>
            <h1 className="question-title">Your career assistant is configured.</h1>
            <ul className="done-checks">
              <li>
                <CheckIcon size={16} /> Your target roles are set
              </li>
              <li>
                <CheckIcon size={16} /> Your preferred locations are saved
              </li>
              <li>
                <CheckIcon size={16} /> Your opportunity filters are ready
              </li>
              <li>
                <CheckIcon size={16} /> Your daily goal is set
              </li>
            </ul>
            <div className={telegramSent ? "telegram-card" : "telegram-card warning"}>
              <span className="icon-badge">
                <SendIcon />
              </span>
              <div>
                <strong>{telegramSent ? "Check Telegram" : "Telegram didn't answer"}</strong>
                <span>
                  {telegramSent
                    ? "Your first message is waiting. Your first cards arrive after the morning check, 10 at a time."
                    : "Your answers are saved. Open the Remui bot on your phone, press Start, then send /start."}
                </span>
              </div>
            </div>
            <button type="button" className="secondary-button" onClick={onHome}>
              <ArrowLeftIcon /> Back to home
            </button>
          </div>
          <ProfilePanel
            questions={setup.questions}
            answers={answers}
            stages={setup.stages}
            title="Your saved profile"
          />
        </div>
      </main>
    );
  }

  return (
    <>
      <StagePage
        stages={setup.stages}
        stageIndex={stageIndex}
        questions={setup.questions}
        answers={answers}
        errors={errors}
        coordinates={coordinates}
        saving={saving}
        locked={replaying}
        onChange={setPageAnswer}
        onContinue={handleContinue}
        onBack={handleBack}
        onHome={onHome}
        onSearchPlaces={searchPlaces}
        onPlaceChosen={rememberPlace}
      />

      {replaying && (
        <button
          type="button"
          className="skip-button"
          onClick={() => {
            skip.current = true;
          }}
        >
          Skip replay
        </button>
      )}

      {cursor && (
        <div
          className={cursor.clicking ? "ghost-cursor clicking" : "ghost-cursor"}
          style={{ left: cursor.x, top: cursor.y }}
          aria-hidden="true"
        >
          <CursorIcon />
        </div>
      )}
    </>
  );
}

type Account = {
  setup: Setup;
  saved: Record<string, string[]>;
  complete: boolean;
};

export default function App() {
  const [path, setPath] = useState(window.location.pathname);
  const [account, setAccount] = useState<Account | null | "loading">("loading");
  const [coordinates, setCoordinates] = useState<Record<string, Coordinates>>({});

  async function refresh() {
    const data = await loadWalkthrough();
    if (data === null) {
      setAccount(null);
      return;
    }
    const saved = savedAnswers(data.setup, data.progress.preferences);
    setAccount({ setup: data.setup, saved, complete: data.progress.next_field === null });
    const found = await locatePlaces(saved.locations ?? []);
    setCoordinates((previous) => ({ ...previous, ...found }));
  }

  useEffect(() => {
    refresh();
    const onBackButton = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onBackButton);
    return () => window.removeEventListener("popstate", onBackButton);
  }, []);

  const complete = account !== "loading" && account !== null && account.complete;

  useEffect(() => {
    if (account === "loading") {
      return;
    }
    if (complete && path.startsWith("/setup")) {
      window.history.replaceState(null, "", "/");
      setPath("/");
    }
    if (!complete && path.startsWith("/settings")) {
      window.history.replaceState(null, "", "/setup");
      setPath("/setup");
    }
  }, [account, path, complete]);

  function goTo(next: string, reload = false) {
    window.history.pushState(null, "", next);
    setPath(next);
    window.scrollTo(0, 0);
    if (reload) {
      refresh();
    }
  }

  function navigate(page: AppPage) {
    goTo(page === "home" ? "/" : `/${page}`);
  }

  if (account === "loading") {
    return null;
  }

  if (path.startsWith("/setup") && !complete) {
    return <Walkthrough onHome={() => goTo("/", true)} />;
  }

  if (!complete || account === null) {
    return <Landing onStart={() => goTo("/setup")} />;
  }

  const active: AppPage = path.startsWith("/settings") ? "settings" : path.startsWith("/jobs") ? "jobs" : path.startsWith("/watch") ? "watch" : path.startsWith("/applications") ? "applications" : path.startsWith("/outreach") ? "outreach" : path.startsWith("/startups") ? "startups" : path.startsWith("/demand") ? "demand" : path.startsWith("/companies") ? "companies" : path.startsWith("/resume") ? "resume" : "home";
  return (
    <AppShell active={active} onNavigate={navigate}>
      <GhostLayer />
      {active === "jobs" ? (
        <Jobs loadJobs={loadJobs} loadJobDetail={loadJobDetail} onViewResume={(key) => goTo(`/resume?job=${key}`)} />
      ) : active === "watch" ? (
        <Watch />
      ) : active === "applications" ? (
        <ApplicationsPage />
      ) : active === "outreach" ? (
        <OutreachPage onOpenJob={(key) => goTo(`/jobs?job=${key}`)} />
      ) : active === "startups" ? (
        <StartupsPage onOpenJob={(key) => goTo(`/jobs?job=${key}`)} />
      ) : active === "demand" ? (
        <DemandPage />
      ) : active === "companies" ? (
        <CompaniesPage />
      ) : active === "resume" ? (
        <ResumePage />
      ) : active === "settings" ? (
        <Settings
          setup={account.setup}
          saved={account.saved}
          coordinates={coordinates}
          onSaved={(changes) => setAccount({ ...account, saved: { ...account.saved, ...changes } })}
          onPlaceChosen={(place) =>
            setCoordinates((previous) => ({ ...previous, [place.label]: { lat: place.lat, lon: place.lon } }))
          }
          saveAnswer={saveAnswer}
          searchPlaces={searchPlaces}
        />
      ) : (
        <HomePage
          onNavigate={navigate}
          loadJobs={loadJobs}
          loadApplications={loadApplications}
          loadActivity={loadActivity}
        />
      )}
    </AppShell>
  );
}
