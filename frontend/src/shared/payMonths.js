// Payroll months are stored by name, for example "December 2026".

const monthName = (offset) => {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth() + offset, 1).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
};

export const currentPayMonth = () => monthName(0);

/** Newest first: `ahead` months to come, this month, then `back` earlier months. */
export const payMonths = (back = 6, ahead = 0) =>
  Array.from({ length: back + ahead + 1 }, (_, index) => monthName(ahead - index));
