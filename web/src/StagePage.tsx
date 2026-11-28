import { useState } from "react";
import type { KeyboardEvent } from "react";
import LocationMap from "./LocationMap";
import { PRESET_PLACES } from "./places";
import type { Coordinates } from "./places";
import type { Place, Question, Stage } from "./types";
import { AlertIcon, ArrowLeftIcon, ArrowRightIcon, CheckIcon, SearchIcon, SparkleIcon } from "./icons";

export type PlaceSearchResult = { places: Place[]; error: string | null };

type Props = {
  stages: Stage[];
  stageIndex: number;
  questions: Question[];
  answers: Record<string, string[]>;
  errors: Record<string, string>;
  coordinates: Record<string, Coordinates>;
  saving: boolean;
  locked: boolean;
  onChange: (field: string, values: string[]) => void;
  onContinue: (drafts: Record<string, string>) => void;
  onBack: () => void;
  onHome: () => void;
  onSearchPlaces: (text: string) => Promise<PlaceSearchResult>;
  onPlaceChosen: (place: Place) => void;
};

export function ProfilePanel({
  questions,
  answers,
  stages,
  title = "Your Remui profile",
}: {
  questions: Question[];
  answers: Record<string, string[]>;
  stages: Stage[];
  title?: string;
}) {
  const ready = questions.every((q) => !q.required || (answers[q.field] ?? []).length > 0);
  return (
    <aside className="profile-panel" aria-label="Your profile so far">
      <div className="profile-head">
        <strong>{title}</strong>
        <span className={ready ? "profile-status ready" : "profile-status"}>
          {ready ? "Ready" : "Building"}
        </span>
      </div>
      {stages.map((stage) => (
        <div key={stage.number} className="profile-group">
          <span className="profile-stage">{stage.title}</span>
          {questions
            .filter((q) => q.stage === stage.number)
            .map((q) => {
              const values = answers[q.field] ?? [];
              return (
                <div key={q.field} className="profile-row">
                  <span className="profile-label">{q.label}</span>
                  {values.length > 0 ? (
                    <span className="profile-values">
                      {q.field === "max_years" && values[0] !== "No limit"
                        ? `Up to ${values[0]} ${values[0] === "1" ? "year" : "years"}`
                        : values.join(" · ")}
                    </span>
                  ) : (
                    <span className="profile-empty">{q.required ? "Not set yet" : "No preference"}</span>
                  )}
                </div>
              );
            })}
        </div>
      ))}
      <p className="profile-foot">These preferences guide which jobs Remui finds. Edit them anytime.</p>
    </aside>
  );
}

function Stepper({ stages, stageIndex }: { stages: Stage[]; stageIndex: number }) {
  return (
    <ol className="stepper" aria-label="Setup progress">
      {stages.map((stage, index) => {
        const state = index < stageIndex ? "done" : index === stageIndex ? "current" : "todo";
        return (
          <li key={stage.number} className={`stepper-item ${state}`}>
            <span className="stepper-dot">{state === "done" ? <CheckIcon size={14} /> : stage.number}</span>
            <span className="stepper-label">{stage.title}</span>
          </li>
        );
      })}
    </ol>
  );
}

type BlockProps = {
  question: Question;
  values: string[];
  error: string | undefined;
  draft: string;
  locked: boolean;
  onChange: (values: string[]) => void;
  onDraft: (text: string) => void;
};

function OptionButtons({ question, values, locked, onChange }: BlockProps) {
  function toggle(option: string) {
    if (question.kind === "one") {
      onChange(values[0] === option && !question.required ? [] : [option]);
    } else if (values.includes(option)) {
      onChange(values.filter((value) => value !== option));
    } else {
      onChange([...values, option]);
    }
  }

  const pill = (option: string) => {
    const selected = values.includes(option);
    return (
      <button
        key={option}
        type="button"
        data-option={option}
        className={selected ? "pill selected" : "pill"}
        aria-pressed={selected}
        disabled={locked}
        onClick={() => toggle(option)}
      >
        {option}
        {selected && (
          <span className="pill-check">
            <CheckIcon size={13} />
          </span>
        )}
      </button>
    );
  };

  const groups = Object.entries(question.groups);
  if (groups.length > 0) {
    return (
      <div className="role-groups">
        {groups.map(([group, options]) => (
          <div key={group} className="role-group">
            <span className="group-title">{group}</span>
            <div className="pills left">{options.map(pill)}</div>
          </div>
        ))}
      </div>
    );
  }

  if (Object.keys(question.notes).length > 0) {
    return (
      <div className="option-cards">
        {question.options.map((option) => {
          const selected = values.includes(option);
          return (
            <button
              key={option}
              type="button"
              data-option={option}
              className={selected ? "option-card selected" : "option-card"}
              aria-pressed={selected}
              disabled={locked}
              onClick={() => toggle(option)}
            >
              <span className="option-card-text">
                <strong>{option}</strong>
                <span>{question.notes[option]}</span>
              </span>
              <span className="option-card-check">{selected && <CheckIcon size={14} />}</span>
            </button>
          );
        })}
      </div>
    );
  }

  const short = question.kind === "one" && question.options.every((option) => option.length <= 8);
  if (short) {
    return (
      <div className="segmented" role="radiogroup" aria-label={question.text}>
        {question.options.map((option) => {
          const selected = values.includes(option);
          return (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={selected}
              data-option={option}
              className={selected ? "segment selected" : "segment"}
              disabled={locked}
              onClick={() => toggle(option)}
            >
              {option}
            </button>
          );
        })}
      </div>
    );
  }

  return <div className="pills left">{question.options.map(pill)}</div>;
}

function TagEntry({ question, values, draft, locked, onChange, onDraft }: BlockProps) {
  const typed = values.filter((value) => !question.options.includes(value));

  function addDraft() {
    const text = draft.trim();
    if (text && !values.includes(text)) {
      onChange([...values, text]);
    }
    onDraft("");
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      addDraft();
    }
  }

  return (
    <div className="entry">
      {typed.map((tag) => (
        <span key={tag} className="tag">
          {tag}
          <button
            type="button"
            aria-label={`Remove ${tag}`}
            disabled={locked}
            onClick={() => onChange(values.filter((value) => value !== tag))}
          >
            ×
          </button>
        </span>
      ))}
      <input
        data-entry="true"
        value={draft}
        placeholder={
          question.field === "reach" || question.field === "target"
            ? "Type a company name, then press Enter"
            : question.options.length > 0 ? "Add another job title, then press Enter" : "Type a word, then press Enter"
        }
        aria-label={question.text}
        disabled={locked}
        onChange={(event) => onDraft(event.target.value)}
        onKeyDown={handleKey}
      />
    </div>
  );
}

type LocationProps = BlockProps & {
  coordinates: Record<string, Coordinates>;
  onSearchPlaces: (text: string) => Promise<PlaceSearchResult>;
  onPlaceChosen: (place: Place) => void;
};

function LocationBlock(props: LocationProps) {
  const { question, values, draft, locked, onChange, onDraft, coordinates, onSearchPlaces, onPlaceChosen } =
    props;
  const [results, setResults] = useState<Place[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [offerTyped, setOfferTyped] = useState(false);
  const [searching, setSearching] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const typed = values.filter((value) => !question.options.includes(value));

  function add(label: string) {
    if (!values.includes(label)) {
      onChange([...values, label]);
    }
    setFocus(label);
  }

  function toggle(option: string) {
    if (values.includes(option)) {
      onChange(values.filter((value) => value !== option));
      setFocus(null);
    } else {
      add(option);
    }
  }

  async function search() {
    const text = draft.trim();
    if (text.length < 2 || searching) {
      return;
    }
    setSearching(true);
    setNotice(null);
    setOfferTyped(false);
    const found = await onSearchPlaces(text);
    setSearching(false);
    if (found.error) {
      setResults([]);
      setNotice(found.error);
      setOfferTyped(true);
      return;
    }
    if (found.places.length === 0) {
      setResults([]);
      setNotice(`We couldn't find "${text}". Check the spelling or try a nearby city.`);
      return;
    }
    setResults(found.places);
  }

  function choose(place: Place) {
    onPlaceChosen(place);
    add(place.label);
    setResults([]);
    setNotice(null);
    onDraft("");
  }

  function addAsTyped() {
    add(draft.trim());
    setNotice(null);
    setOfferTyped(false);
    onDraft("");
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") {
      event.preventDefault();
      search();
    }
    if (event.key === "Escape") {
      setResults([]);
    }
  }

  return (
    <div className="location-block">
      <div className="pills left">
        {question.options.map((option) => {
          const selected = values.includes(option);
          return (
            <button
              key={option}
              type="button"
              data-option={option}
              className={selected ? "pill selected" : "pill"}
              aria-pressed={selected}
              disabled={locked}
              onClick={() => toggle(option)}
            >
              {option}
              {selected && (
                <span className="pill-check">
                  <CheckIcon size={13} />
                </span>
              )}
            </button>
          );
        })}
        {typed.map((label) => (
          <span key={label} className="pill selected typed">
            {label}
            <button
              type="button"
              className="pill-remove"
              aria-label={`Remove ${label}`}
              disabled={locked}
              onClick={() => onChange(values.filter((value) => value !== label))}
            >
              ×
            </button>
          </span>
        ))}
      </div>

      <div className="place-search">
        <div className="entry">
          <SearchIcon size={18} />
          <input
            data-entry="true"
            value={draft}
            placeholder="Search another city, province or country"
            aria-label="Search for a place"
            disabled={locked}
            onChange={(event) => {
              onDraft(event.target.value);
              setResults([]);
            }}
            onKeyDown={handleKey}
          />
          <button type="button" className="search-button" disabled={locked || searching} onClick={search}>
            {searching ? "Searching" : "Search"}
          </button>
        </div>
        {results.length > 0 && (
          <ul className="place-results" role="listbox" aria-label="Matching places">
            {results.map((place) => (
              <li key={place.label}>
                <button type="button" onClick={() => choose(place)}>
                  <strong>{place.label}</strong>
                  <span>{place.detail}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {notice && (
          <p className="inline-notice">
            {notice}
            {offerTyped && (
              <button type="button" onClick={addAsTyped}>
                Add "{draft.trim()}" as typed
              </button>
            )}
          </p>
        )}
      </div>

      <LocationMap locations={values} coordinates={{ ...PRESET_PLACES, ...coordinates }} focus={focus} />
    </div>
  );
}

export function QuestionBlock(props: LocationProps) {
  const { question, error, coordinates, onSearchPlaces, onPlaceChosen, ...rest } = props;
  const blockProps: BlockProps = { question, error, ...rest };
  return (
    <section className="question-block" data-field={question.field}>
      <div className="question-head">
        <h2>{question.text}</h2>
        {!question.required && <span className="optional-badge">Optional</span>}
      </div>
      <p className="question-why">{question.description}</p>

      {question.field === "locations" ? (
        <LocationBlock
          {...blockProps}
          coordinates={coordinates}
          onSearchPlaces={onSearchPlaces}
          onPlaceChosen={onPlaceChosen}
        />
      ) : (
        <>
          {question.options.length > 0 && <OptionButtons {...blockProps} />}
          {question.pattern && <TagEntry {...blockProps} />}
        </>
      )}

      {error && (
        <p className="tip warning" aria-live="polite">
          <span className="tip-icon">
            <AlertIcon size={18} />
          </span>
          <span>{error}</span>
        </p>
      )}
    </section>
  );
}

export default function StagePage({
  stages,
  stageIndex,
  questions,
  answers,
  errors,
  coordinates,
  saving,
  locked,
  onChange,
  onContinue,
  onBack,
  onHome,
  onSearchPlaces,
  onPlaceChosen,
}: Props) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const stage = stages[stageIndex];
  const stageQuestions = questions.filter((q) => q.stage === stage.number);
  const isLast = stageIndex === stages.length - 1;

  function setDraft(field: string, text: string) {
    setDrafts((previous) => ({ ...previous, [field]: text }));
  }

  function submit() {
    const pending = drafts;
    setDrafts({});
    onContinue(pending);
  }

  return (
    <div className="shell">
      <header className="shell-top">
        <button type="button" className="wordmark wordmark-button" onClick={onHome}>
          Remui <span>AI</span>
        </button>
        <Stepper stages={stages} stageIndex={stageIndex} />
        <span className="shell-count">
          Stage {stageIndex + 1} of {stages.length}
        </span>
      </header>

      <div className="shell-body">
        <main className="stage-main">
          <span className="eyebrow">
            <SparkleIcon size={15} /> Stage {stage.number} · {stage.title}
          </span>
          <p className="stage-intro">{stage.description}</p>

          {stageQuestions.map((question) => (
            <QuestionBlock
              key={question.field}
              question={question}
              values={answers[question.field] ?? []}
              error={errors[question.field]}
              draft={drafts[question.field] ?? ""}
              locked={locked}
              coordinates={coordinates}
              onChange={(next) => onChange(question.field, next)}
              onDraft={(text) => setDraft(question.field, text)}
              onSearchPlaces={onSearchPlaces}
              onPlaceChosen={onPlaceChosen}
            />
          ))}

          <div className="stage-footer">
            <button
              type="button"
              className="icon-button"
              aria-label="Previous stage"
              disabled={locked || stageIndex === 0}
              onClick={onBack}
            >
              <ArrowLeftIcon />
            </button>
            <span className="stage-footer-note">You can change any of this later.</span>
            <button type="button" className="primary-button" disabled={locked || saving} onClick={submit}>
              {saving ? "Saving" : isLast ? "Finish setup" : "Continue"}
              <ArrowRightIcon />
            </button>
          </div>
        </main>

        <ProfilePanel questions={questions} answers={answers} stages={stages} />
      </div>
    </div>
  );
}
