export type Preferences = {
  role_types: string[];
  job_types: string[];
  locations: string[];
  arrangements: string[];
  company_types: string[];
  work_authorization: string | null;
  hidden_title_words: string[];
  avoid: string[];
  max_years: number | "No limit" | null;
  daily_goal: number | null;
  student_anywhere?: string | null;
  career_stage?: string | null;
  start_term?: string | null;
  reach?: string[];
  target?: string[];
  startups?: string[];
};

export type Stage = {
  number: number;
  title: string;
  description: string;
};

export type Question = {
  field: keyof Preferences;
  stage: number;
  label: string;
  text: string;
  description: string;
  kind: "one" | "many";
  required: boolean;
  options: string[];
  groups: Record<string, string[]>;
  notes: Record<string, string>;
  pattern: string | null;
  format_hint: string;
  suggested: string[];
};

export type Setup = {
  stages: Stage[];
  questions: Question[];
};

export type Progress = {
  preferences: Preferences;
  next_field: keyof Preferences | null;
  message: string | null;
};

export type Answer = {
  field: keyof Preferences;
  values: string[];
};

export type Place = {
  label: string;
  detail: string;
  lat: number;
  lon: number;
};

export type AnswerError = {
  field: string;
  message: string;
};

export type FinishResult = {
  telegram_sent: boolean;
};

export type JobRow = {
  key: string;
  title: string;
  company: string;
  location: string;
  url: string;
  source: string;
  status: "analyzed" | "shown" | "skipped" | "tailored" | "applied" | "rejected";
  match: number | null;
  closes_on: string | null;
  rejected_reason: string | null;
  workplace: string | null;
  employment: string | null;
  posted_at: string | null;
  matched: string[];
  missing: string[];
  active: "running" | "waiting" | null;
  junior_dev: boolean;
  batch: number | null;
  term: string | null;
};

export type ApplicationRow = {
  company: string;
  title: string;
  url: string;
  stage: string;
  applied_at: string | null;
};

export type Applications = {
  applied_today: number;
  daily_goal: number | null;
  items: ApplicationRow[];
};

export type RequirementView = {
  skill: string;
  quote: string;
  importance: "must" | "nice";
  status: "strong" | "partial" | "missing" | "ignore";
  evidence_ids: string[];
  reason: string;
};

export type JobDetail = JobRow & {
  locations: string[];
  description: string | null;
  field_fit_reason: string;
  seniority: string;
  years_required: number | null;
  sponsorship: string;
  notes: string[];
  requirements: RequirementView[];
};

export type LastCheck = {
  status: string;
  stage: string | null;
  counts: Record<string, number>;
  started_at: string;
  finished_at: string | null;
};

export type EventRow = {
  at: string;
  agent: string;
  type: string;
  message: string;
};

export type Activity = {
  last_check: LastCheck | null;
  events: EventRow[];
};
