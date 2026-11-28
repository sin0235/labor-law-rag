'use client';

import React from 'react';
import { ActiveThemeProvider } from '../themes/active-theme';
import { LexiAuthProvider } from './lexi-auth-provider';

export default function Providers({
  activeThemeValue,
  children
}: {
  activeThemeValue: string;
  children: React.ReactNode;
}) {
  return (
    <ActiveThemeProvider initialTheme={activeThemeValue}>
      <LexiAuthProvider>{children}</LexiAuthProvider>
    </ActiveThemeProvider>
  );
}
