'use client';

import { usePathname } from 'next/navigation';
import { useMemo } from 'react';

const ROUTE_TITLES: Record<string, string> = {
  dashboard: 'Bảng điều khiển',
  overview: 'Tổng quan',
  users: 'Người dùng & Phân quyền',
  conversations: 'Hội thoại & Guardrails',
  system: 'Hệ thống & Cache'
};

export function useBreadcrumbs() {
  const pathname = usePathname();
  return useMemo(() => {
    const clean = pathname.replace(/^\/admin/, '').replace(/\/+$/, '');
    const segments = clean.split('/').filter(Boolean);
    return segments.map((segment, index) => {
      const path = `/${segments.slice(0, index + 1).join('/')}`;
      return {
        title: ROUTE_TITLES[segment] ?? segment.charAt(0).toUpperCase() + segment.slice(1),
        link: path
      };
    });
  }, [pathname]);
}
