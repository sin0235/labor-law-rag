'use client';

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail
} from '@/components/ui/sidebar';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import {
  IconLayoutDashboard,
  IconUsers,
  IconMessages,
  IconServer,
  IconScale,
  IconArrowLeft
} from '@tabler/icons-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useLexiAuth } from './lexi-auth-provider';

const NAV_ITEMS = [
  {
    title: 'Tổng quan',
    url: '/dashboard/overview',
    icon: IconLayoutDashboard
  },
  {
    title: 'Người dùng & Quyền',
    url: '/dashboard/users',
    icon: IconUsers
  },
  {
    title: 'Hội thoại & Guardrails',
    url: '/dashboard/conversations',
    icon: IconMessages
  },
  {
    title: 'Hệ thống & Cache',
    url: '/dashboard/system',
    icon: IconServer
  }
];

export default function AppSidebar() {
  const pathname = usePathname();
  const { user } = useLexiAuth();

  return (
    <Sidebar collapsible='icon'>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size='lg' render={<Link href='/dashboard/overview' />}>
              <div className='bg-primary text-primary-foreground flex aspect-square size-8 items-center justify-center rounded-lg'>
                <IconScale className='size-4' />
              </div>
              <div className='grid flex-1 text-left text-sm leading-tight'>
                <span className='truncate font-semibold'>Lexi Admin</span>
                <span className='text-muted-foreground truncate text-xs'>
                  Pháp luật Lao động VN
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent className='overflow-x-hidden'>
        <SidebarGroup>
          <SidebarGroupLabel>Quản trị hệ thống</SidebarGroupLabel>
          <SidebarMenu>
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = pathname.includes(item.url);
              return (
                <SidebarMenuItem key={item.url}>
                  <SidebarMenuButton
                    tooltip={item.title}
                    isActive={active}
                    render={<Link href={item.url} />}
                  >
                    <Icon />
                    <span>{item.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              );
            })}
          </SidebarMenu>
        </SidebarGroup>

        <SidebarGroup>
          <SidebarGroupLabel>Lối tắt</SidebarGroupLabel>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                tooltip='Quay lại Lexi Chat'
                onClick={() => {
                  window.location.href = '/#chat';
                }}
              >
                <IconArrowLeft />
                <span>Quay lại Lexi Chat</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter>
        {user && (
          <div className='flex items-center gap-2.5 px-2 py-1.5'>
            <Avatar className='h-8 w-8 rounded-lg'>
              <AvatarImage src={user.avatar_url} alt={user.name || user.email} />
              <AvatarFallback className='rounded-lg text-xs'>AD</AvatarFallback>
            </Avatar>
            <div className='grid flex-1 text-left text-xs leading-tight group-data-[collapsible=icon]:hidden'>
              <span className='truncate font-medium'>{user.name || 'Admin'}</span>
              <span className='text-muted-foreground truncate'>{user.email}</span>
            </div>
          </div>
        )}
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
