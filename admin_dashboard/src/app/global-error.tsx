'use client';

export default function GlobalError({
  error,
  reset
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang='vi'>
      <body className='bg-background text-foreground flex min-h-screen items-center justify-center p-6'>
        <div className='max-w-md space-y-4 text-center'>
          <h2 className='text-xl font-semibold'>Đã xảy ra lỗi hiển thị</h2>
          <p className='text-muted-foreground text-sm'>{error.message}</p>
          <button
            type='button'
            onClick={() => reset()}
            className='bg-primary text-primary-foreground rounded-md px-4 py-2 text-sm font-medium'
          >
            Thử lại
          </button>
        </div>
      </body>
    </html>
  );
}
