import type { Metadata } from 'next';
import React from 'react';

export const metadata: Metadata = {
  title: 'Portal Gestoría | Simbionte',
  description: 'Carga segura de balance histórico 3 meses para tu restaurante en Simbionte.',
  robots: {
    index: false,
    follow: false,
    nocache: true,
  },
};

export default function AdvisorBaselineLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <>{children}</>;
}
