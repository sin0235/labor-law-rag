import Providers from '@/components/layout/providers';
import { Toaster } from '@/components/ui/sonner';
import { fontVariables } from '@/components/themes/font.config';
import { DEFAULT_THEME } from '@/components/themes/theme.config';
import ThemeProvider from '@/components/themes/theme-provider';
import { cn } from '@/lib/utils';
import type { Metadata, Viewport } from 'next';
import '../styles/globals.css';

export const metadata: Metadata = {
  title: {
    default: 'Lexi Admin — Quản trị Hệ thống Pháp luật Lao động',
    template: '%s | Lexi Admin'
  },
  description:
    'Trang quản trị người dùng, kiểm duyệt Guardrails, ngữ cảnh hội thoại và hệ thống Lexi.',
  icons: {
    icon: '/static/img/logo-without-text.svg',
    shortcut: '/favicon.ico'
  }
};

export const viewport: Viewport = {
  themeColor: '#ffffff'
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang='vi' suppressHydrationWarning data-theme={DEFAULT_THEME}>
      <body
        className={cn(
          'bg-background overflow-x-hidden overscroll-none font-sans antialiased',
          fontVariables
        )}
      >
        <ThemeProvider
          attribute='class'
          defaultTheme='system'
          enableSystem
          disableTransitionOnChange
          enableColorScheme
        >
          <Providers activeThemeValue={DEFAULT_THEME}>
            <Toaster richColors position='top-right' />
            {children}
          </Providers>
        </ThemeProvider>
      </body>
    </html>
  );
}
