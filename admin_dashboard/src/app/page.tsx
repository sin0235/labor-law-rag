'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function AdminRootPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace('/dashboard/overview');
  }, [router]);

  return (
    <div className='text-muted-foreground flex min-h-screen items-center justify-center text-sm'>
      Đang chuyển hướng vào bảng điều khiển quản trị Lexi…
    </div>
  );
}
