/** A scale that holds every figure and zero, with three to five round marks. */
export function axis(values: number[]): { lo: number; hi: number; ticks: number[] } {
  const min = Math.min(0, ...values), max = Math.max(0, ...values), range = max - min || 1;
  const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((s) => range / s <= 3.5) ?? range / 3;
  const from = Math.floor(min / step + 1e-9), to = Math.max(from + 1, Math.ceil(max / step - 1e-9));
  const ticks = Array.from({ length: to - from + 1 }, (_, i) => Math.round((from + i) * step * 1e6) / 1e6);
  return { lo: ticks[0], hi: ticks.at(-1)!, ticks };
}
export const mean = (xs: number[]): number => xs.reduce((a, b) => a + b, 0) / (xs.length || 1);
