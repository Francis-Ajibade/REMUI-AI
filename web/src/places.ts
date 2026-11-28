export type Coordinates = { lat: number; lon: number };

export const REMOTE_CHOICE = "Remote (anywhere)";

export const PRESET_PLACES: Record<string, Coordinates> = {
  "Saint John, NB": { lat: 45.2733, lon: -66.0633 },
  "Fredericton, NB": { lat: 45.9636, lon: -66.6431 },
  "Moncton, NB": { lat: 46.0878, lon: -64.7782 },
  "Halifax, NS": { lat: 44.6488, lon: -63.5752 },
};
