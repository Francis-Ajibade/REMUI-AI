import { useState } from "react";
import { QuestionBlock } from "./StagePage";
import type { PlaceSearchResult } from "./StagePage";
import type { Coordinates } from "./places";
import type { Answer, Place, Setup } from "./types";
import { CheckIcon } from "./icons";

type Props = {
  setup: Setup;
  saved: Record<string, string[]>;
  coordinates: Record<string, Coordinates>;
  onSaved: (changes: Record<string, string[]>) => void;
  onPlaceChosen: (place: Place) => void;
  saveAnswer: (answer: Answer) => Promise<string | null>;
  searchPlaces: (text: string) => Promise<PlaceSearchResult>;
};

function sameValues(first: string[], second: string[]) {
  return first.length === second.length && [...first].sort().join("\n") === [...second].sort().join("\n");
}

export default function Settings({
  setup,
  saved,
  coordinates,
  onSaved,
  onPlaceChosen,
  saveAnswer,
  searchPlaces,
}: Props) {
  const [answers, setAnswers] = useState<Record<string, string[]>>(saved);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  function finalValues() {
    const final: Record<string, string[]> = {};
    for (const question of setup.questions) {
      const values = answers[question.field] ?? [];
      const draft = (drafts[question.field] ?? "").trim();
      const addDraft = draft && question.field !== "locations" && !values.includes(draft);
      final[question.field] = addDraft ? [...values, draft] : values;
    }
    return final;
  }

  const final = finalValues();
  const changed = setup.questions.filter((question) => !sameValues(final[question.field], saved[question.field] ?? []));

  function edit(field: string, values: string[]) {
    setAnswers((previous) => ({ ...previous, [field]: values }));
    setNotice(null);
  }

  function discard() {
    setAnswers(saved);
    setDrafts({});
    setErrors({});
    setNotice(null);
  }

  async function save() {
    setSaving(true);
    setErrors({});
    setNotice(null);
    const found: Record<string, string> = {};
    const stored: Record<string, string[]> = {};
    for (const question of changed) {
      const message = await saveAnswer({ field: question.field, values: final[question.field] });
      if (message) {
        found[question.field] = message;
      } else {
        stored[question.field] = final[question.field];
      }
    }
    setAnswers(final);
    setDrafts({});
    onSaved(stored);
    setErrors(found);
    setSaving(false);
    const count = Object.keys(stored).length;
    if (count > 0 && Object.keys(found).length === 0) {
      setNotice(`Saved ${count} ${count === 1 ? "change" : "changes"}. Your next check uses them.`);
    }
  }

  return (
    <div className="settings">
      <header className="page-head">
        <h1 className="page-title">Settings</h1>
        <p className="page-lede">
          Everything you answered in the walkthrough. Change any of it, then save. Only the answers you changed are
          saved.
        </p>
      </header>

      {setup.stages.map((stage) => (
        <section key={stage.number} className="settings-stage">
          <div className="settings-stage-head">
            <span className="settings-stage-number">{stage.number}</span>
            <div>
              <h2>{stage.title}</h2>
              <p>{stage.description}</p>
            </div>
          </div>
          {setup.questions
            .filter((question) => question.stage === stage.number)
            .map((question) => (
              <QuestionBlock
                key={question.field}
                question={question}
                values={answers[question.field] ?? []}
                error={errors[question.field]}
                draft={drafts[question.field] ?? ""}
                locked={saving}
                coordinates={coordinates}
                onChange={(next) => edit(question.field, next)}
                onDraft={(text) => setDrafts((previous) => ({ ...previous, [question.field]: text }))}
                onSearchPlaces={searchPlaces}
                onPlaceChosen={onPlaceChosen}
              />
            ))}
        </section>
      ))}

      <div className={changed.length > 0 || notice ? "save-bar visible" : "save-bar"} aria-live="polite">
        {notice ? (
          <span className="save-bar-note saved">
            <CheckIcon size={16} /> {notice}
          </span>
        ) : (
          <span className="save-bar-note">
            {changed.length === 1 ? "1 unsaved change" : `${changed.length} unsaved changes`}
            {changed.length > 0 && <span>: {changed.map((question) => question.label).join(", ")}</span>}
          </span>
        )}
        {changed.length > 0 && (
          <div className="save-bar-actions">
            <button type="button" className="secondary-button" disabled={saving} onClick={discard}>
              Discard
            </button>
            <button type="button" className="primary-button" disabled={saving} onClick={save}>
              {saving ? "Saving" : "Save changes"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
