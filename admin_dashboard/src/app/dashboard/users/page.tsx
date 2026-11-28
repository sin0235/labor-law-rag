'use client';

import PageContainer from '@/components/layout/page-container';
import { useLexiAuth } from '@/components/layout/lexi-auth-provider';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow
} from '@/components/ui/table';
import {
  type AdminUserRow,
  fetchAdminUsers,
  updateAdminUserRole
} from '@/lib/admin-api';
import { IconRefresh, IconShieldCheck, IconUser } from '@tabler/icons-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

export default function UsersPage() {
  const { user: currentUser, csrfToken } = useLexiAuth();
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [defaultAdmins, setDefaultAdmins] = useState<string[]>([]);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async (search = '') => {
    setLoading(true);
    try {
      const data = await fetchAdminUsers(search);
      setUsers(data.users);
      setDefaultAdmins(data.default_admin_emails);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không tải được danh sách người dùng');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleToggleRole = async (row: AdminUserRow) => {
    const nextRole = row.role === 'admin' ? 'user' : 'admin';
    setBusyId(row.id);
    try {
      await updateAdminUserRole(row.id, nextRole, csrfToken);
      toast.success(
        `Đã chuyển vai trò ${row.email} sang ${nextRole === 'admin' ? 'Admin' : 'User'}`
      );
      await load(query);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không thể đổi vai trò');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <PageContainer
      pageTitle='Người dùng & Phân quyền'
      pageDescription='Quản lý tài khoản đăng nhập Google OAuth. Email mặc định có quyền Admin được bảo vệ không thể hạ quyền.'
      pageHeaderAction={
        <Button variant='outline' size='sm' onClick={() => void load(query)} disabled={loading}>
          <IconRefresh className='mr-1.5 h-4 w-4' />
          Làm mới
        </Button>
      }
    >
      <Card>
        <CardHeader className='flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between'>
          <div>
            <CardTitle>Danh sách tài khoản ({users.length})</CardTitle>
            <CardDescription>
              Admin mặc định: {defaultAdmins.join(', ') || 'phuctoan235@gmail.com'}
            </CardDescription>
          </div>
          <form
            className='flex gap-2'
            onSubmit={(e) => {
              e.preventDefault();
              void load(query);
            }}
          >
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder='Tìm theo email hoặc tên…'
              className='w-60'
            />
            <Button type='submit' size='sm'>
              Tìm
            </Button>
          </form>
        </CardHeader>
        <CardContent>
          <div className='overflow-x-auto rounded-md border'>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Tài khoản</TableHead>
                  <TableHead>Vai trò</TableHead>
                  <TableHead className='text-right'>Hội thoại</TableHead>
                  <TableHead className='text-right'>Phiên</TableHead>
                  <TableHead>Đăng nhập gần nhất</TableHead>
                  <TableHead className='text-right'>Thao tác</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6} className='text-muted-foreground py-8 text-center'>
                      {loading ? 'Đang tải…' : 'Chưa có người dùng nào đăng nhập.'}
                    </TableCell>
                  </TableRow>
                ) : (
                  users.map((row) => {
                    const isProtected = defaultAdmins.includes(row.email.toLowerCase());
                    const isSelf = currentUser?.id === row.id;
                    const disabled = busyId === row.id || (row.role === 'admin' && (isProtected || isSelf));
                    return (
                      <TableRow key={row.id}>
                        <TableCell>
                          <div className='flex items-center gap-2.5'>
                            <Avatar className='h-8 w-8'>
                              <AvatarImage src={row.avatar_url} alt={row.name || row.email} />
                              <AvatarFallback>{(row.name || row.email)[0]?.toUpperCase()}</AvatarFallback>
                            </Avatar>
                            <div className='min-w-0'>
                              <p className='truncate text-sm font-medium'>{row.name || 'Chưa đặt tên'}</p>
                              <p className='text-muted-foreground truncate text-xs'>{row.email}</p>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge variant={row.role === 'admin' ? 'default' : 'secondary'} className='gap-1'>
                            {row.role === 'admin' ? (
                              <IconShieldCheck className='h-3.5 w-3.5' />
                            ) : (
                              <IconUser className='h-3.5 w-3.5' />
                            )}
                            {row.role === 'admin' ? 'Admin' : 'User'}
                            {isProtected ? ' (Mặc định)' : ''}
                          </Badge>
                        </TableCell>
                        <TableCell className='text-right'>{row.conversation_count}</TableCell>
                        <TableCell className='text-right'>{row.active_sessions}</TableCell>
                        <TableCell className='text-muted-foreground text-xs'>
                          {row.last_login_at
                            ? new Date(row.last_login_at).toLocaleString('vi-VN')
                            : '—'}
                        </TableCell>
                        <TableCell className='text-right'>
                          <Button
                            size='sm'
                            variant={row.role === 'admin' ? 'outline' : 'default'}
                            disabled={disabled}
                            onClick={() => void handleToggleRole(row)}
                          >
                            {row.role === 'admin' ? 'Hạ về User' : 'Cấp quyền Admin'}
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })
                )}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
    </PageContainer>
  );
}
