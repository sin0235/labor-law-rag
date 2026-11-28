'use client';

import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu';
import { useLexiAuth } from './lexi-auth-provider';
import { IconLogout, IconMessageChatbot, IconShieldCheck } from '@tabler/icons-react';

export function UserNav() {
  const { user, logout } = useLexiAuth();
  if (!user) return null;

  const initials = (user.name || user.email || 'A')
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('');

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button variant='ghost' className='relative h-8 w-8 rounded-full'>
            <Avatar className='h-8 w-8'>
              <AvatarImage src={user.avatar_url} alt={user.name || user.email} />
              <AvatarFallback>{initials || 'AD'}</AvatarFallback>
            </Avatar>
          </Button>
        }
      />
      <DropdownMenuContent className='w-60' align='end'>
        <DropdownMenuLabel className='font-normal'>
          <div className='flex flex-col space-y-1'>
            <p className='text-sm leading-none font-medium'>{user.name || 'Quản trị viên'}</p>
            <p className='text-muted-foreground text-xs leading-none'>{user.email}</p>
            <span className='text-primary inline-flex items-center gap-1 pt-1 text-[11px] font-medium'>
              <IconShieldCheck className='h-3.5 w-3.5' />
              Vai trò: Quản trị viên (Admin)
            </span>
          </div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => (window.location.href = '/#chat')}>
          <IconMessageChatbot className='mr-2 h-4 w-4' />
          Về trang hỏi đáp Lexi
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => void logout()}>
          <IconLogout className='mr-2 h-4 w-4' />
          Đăng xuất
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
