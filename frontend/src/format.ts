/** Decimal gigabytes with one decimal place — the single GB formatter for the UI. */
export function formatGB(bytes: number): string {
  return (bytes / 1e9).toFixed(1);
}
