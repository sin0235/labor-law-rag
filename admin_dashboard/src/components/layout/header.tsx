'use client';

import { Separator } from '../ui/separator';
import { Breadcrumbs } from '../breadcrumbs';
import { ThemeSelector } from '../themes/theme-selector';
import { ThemeModeToggle } from '../themes/theme-mode-toggle';
import { SidebarToggle } from './sidebar-toggle';
import { UserNav } from './user-nav';
import { Button } from '../ui/button';
import { IconArrowUpRight } from '@tabler/icons-react';

export default function Header() {
  return (
    <header className='flex h-14 shrink-0 items-center gap-3 border-b px-3 md:px-4'>
      <div className='flex min-w-0 flex-1 items-center'>
        <SidebarToggle />
        <Separator
          orientation='vertical'
          className='mr-3 ml-1.5 data-vertical:h-4 data-vertical:self-center'
        />
        <Breadcrumbs />
      </div>

      <div className='flex shrink-0 items-center gap-1.5'>
        <Button
          variant='outline'
          size='sm'
          className='hidden gap-1 text-xs sm:inline-flex'
          onClick={() => {
            window.location.href = '/#chat';
          }}
        >
          Mở Lexi Chat
          <IconArrowUpRight className='h-3.5 w-3.5' />
        </Button>
        <ThemeModeToggle />
        <div className='hidden sm:block'>
          <ThemeSelector />
        </div>
        <UserNav />
      </div>
    </header>
  );
}
