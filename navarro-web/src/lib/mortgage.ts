// Amortización francesa (pagos fijos). Fórmula: M = P · r / (1 − (1 + r)^−n), r = tasa anual / 12, n = meses.
export function monthlyPayment(principal: number, annualRatePct: number, years: number): number {
  const n = Math.round(years * 12);
  if (principal <= 0 || n <= 0) return 0;
  const r = annualRatePct / 100 / 12;
  if (r === 0) return principal / n;
  return principal * r / (1 - Math.pow(1 + r, -n));
}
export function schedule(principal: number, annualRatePct: number, years: number) {
  const m = monthlyPayment(principal, annualRatePct, years);
  const n = Math.round(years * 12);
  return { monthly: m, total: m * n, interest: m * n - principal };
}
