/** How long a photo may show, in the picker; another saved length is added to them. */
export const PHOTO_LENGTHS = [15, 30, 60, 120, 300, 600, 1800, 3600, 21600, 86400] as const;

/** "15 s", "2 min", "1 h", "90 s". */
export function photoLength(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} s`;
}
