import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Observatory — GERT',
  description:
    'A prospective, hash-chained forecast ledger for ERCOT: tail-risk outlook, reserve-margin odds, live calibration gates and an open forecasting arena.',
};

export default function ObservatoryLayout({ children }: { children: React.ReactNode }) {
  return children;
}
