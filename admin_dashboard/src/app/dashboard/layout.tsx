'use client';

import AppSidebar from '@/components/layout/app-sidebar';
import Header from '@/components/layout/header';
import { useLexiAuth } from '@/components/layout/lexi-auth-provider';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar';
import { IconLock, IconLogin, IconShieldOff } from '@tabler/icons-react';
import React from 'react';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { loading, authenticated, isAdmin, user, logout } = useLexiAuth();

  if (loading) {
    return (
      <div className='bg-background flex min-h-screen items-center justify-center p-6'>
        <div className='text-muted-foreground text-sm'>Đang kiểm tra phiên quản trị Lexi…</div>
      </div>
    );
  }

  if (!authenticated) {
    return (
      <div className='bg-muted/30 flex min-h-screen items-center justify-center p-6'>
        <Card className='w-full max-w-md'>
          <CardHeader className='space-y-2 text-center'>
            <div className='bg-primary/10 text-primary mx-auto flex h-12 w-12 items-center justify-center rounded-full'>
              <IconLock className='h-6 w-6' />
            </div>
            <CardTitle>Đăng nhập Quản trị Lexi</CardTitle>
            <CardDescription>
              Sử dụng tài khoản Google có vai trò <strong>Admin</strong> (mặc định:{' '}
              <code>phuctoan235@gmail.com</code>) để truy cập bảng điều khiển.
            </CardDescription>
          </CardHeader>
          <CardContent className='flex flex-col gap-3'>
            <Button
              className='w-full gap-2'
              onClick={() => {
                window.location.href = '/api/auth/google/login?next=%2Fadmin%2Fdashboard%2Foverview%2F';
              }}
            >
              <IconLogin className='h-4 w-4' />
              Đăng nhập bằng Google
            </Button>
            <Button
              variant='outline'
              className='w-full'
              onClick={() => {
                window.location.href = '/#chat';
              }}
            >
              Quay lại trang hỏi đáp Lexi
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (!isAdmin) {
    return (
      <div className='bg-muted/30 flex min-h-screen items-center justify-center p-6'>
        <Card className='w-full max-w-md'>
          <CardHeader className='space-y-2 text-center'>
            <div className='bg-destructive/10 text-destructive mx-auto flex h-12 w-12 items-center justify-center rounded-full'>
              <IconShieldOff className='h-6 w-6' />
            </div>
            <CardTitle>Không có quyền truy cập (403)</CardTitle>
            <CardDescription>
              Tài khoản <strong>{user?.email}</strong> hiện đang ở vai trò{' '}
              <code>{user?.role ?? 'user'}</code>. Khu vực này chỉ dành cho Quản trị viên Lexi.
            </CardDescription>
          </CardHeader>
          <CardContent className='flex flex-col gap-2.5'>
            <Button
              className='w-full'
              onClick={() => {
                window.location.href = '/#chat';
              }}
            >
              Quay lại Lexi Chat
            </Button>
            <Button variant='outline' className='w-full' onClick={() => void logout()}>
              Đăng xuất để đổi tài khoản
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <SidebarProvider defaultOpen={true}>
      <AppSidebar />
      <SidebarInset>
        <Header />
        <main className='flex flex-1 flex-col overflow-x-hidden'>{children}</main>
      </SidebarInset>
    </SidebarProvider>
  );
}
