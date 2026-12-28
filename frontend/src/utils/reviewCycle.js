/**
 * The company year runs April to March and is named after the year it ends in.
 * Every dashboard uses these names, so a review saved in one is found in the others.
 */
export function currentReviewCycle(date = new Date(), frequency = 'Quarterly') {
  const month = date.getMonth();
  const fiscalMonth = (month + 9) % 12;
  const year = `FY${String((month >= 3 ? date.getFullYear() + 1 : date.getFullYear()) % 100).padStart(2, '0')}`;
  const wanted = String(frequency).toLowerCase();
  if (wanted.startsWith('annual') || wanted.startsWith('year')) return year;
  if (wanted.startsWith('half')) return `H${fiscalMonth < 6 ? 1 : 2} ${year}`;
  return `Q${Math.floor(fiscalMonth / 3) + 1} ${year}`;
}

/** The current quarter first, then the ones before it. */
export function recentReviewCycles(count = 4, date = new Date()) {
  return Array.from({ length: count }, (_, index) =>
    currentReviewCycle(new Date(date.getFullYear(), date.getMonth() - index * 3, 1)));
}
