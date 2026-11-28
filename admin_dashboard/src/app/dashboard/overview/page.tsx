'use client';

import PageContainer from '@/components/layout/page-container';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { type AdminOverviewResponse, fetchAdminOverview } from '@/lib/admin-api';
import {
  IconDatabase,
  IconMessages,
  IconRefresh,
  IconShieldCheck,
  IconUsers
} from '@tabler/icons-react';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from 'recharts';
import { toast } from 'sonner';

const STATUS_BADGE: Record<string, { label: string; variant: 'default' | 'secondary' | 'destructive' | 'outline' }> = {
  ANSWERED: { label: 'Đã trả lời', variant: 'default' },
  PARTIAL: { label: 'Trả lời một phần', variant: 'secondary' },
  OUT_OF_SCOPE: { label: 'Ngoài phạm vi', variant: 'outline' },
  BLOCKED_UNSAFE: { label: 'Guardrails chặn', variant: 'destructive' }
};

export default function OverviewPage() {
  const [data, setData] = useState<AdminOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchAdminOverview();
      setData(res);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không tải được dữ liệu tổng quan');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const counts = data?.counts;
  const sys = data?.system;

  return (
    <PageContainer
      isLoading={loading && !data}
      pageTitle='Tổng quan quản trị Lexi'
      pageDescription='Theo dõi người dùng Google OAuth, hoạt động hỏi đáp pháp luật lao động, Guardrails và trạng thái GPU Worker r9.'
      pageHeaderAction={
        <Button variant='outline' size='sm' onClick={() => void load()} disabled={loading}>
          <IconRefresh className='mr-1.5 h-4 w-4' />
          Làm mới
        </Button>
      }
    >
      <div className='space-y-6'>
        <div className='grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4'>
          <Card>
            <CardHeader className='flex flex-row items-center justify-between space-y-0 pb-2'>
              <CardTitle className='text-sm font-medium'>Người dùng Google</CardTitle>
              <IconUsers className='text-muted-foreground h-4 w-4' />
            </CardHeader>
            <CardContent>
              <div className='text-2xl font-bold'>{counts?.users ?? 0}</div>
              <p className='text-muted-foreground text-xs'>
                {counts?.admins ?? 0} quản trị viên · {counts?.active_sessions ?? 0} phiên hoạt động
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className='flex flex-row items-center justify-between space-y-0 pb-2'>
              <CardTitle className='text-sm font-medium'>Cuộc trò chuyện</CardTitle>
              <IconMessages className='text-muted-foreground h-4 w-4' />
            </CardHeader>
            <CardContent>
              <div className='text-2xl font-bold'>{counts?.conversations ?? 0}</div>
              <p className='text-muted-foreground text-xs'>
                {counts?.messages ?? 0} tin nhắn · {counts?.answered_total ?? 0} lượt trả lời luật
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className='flex flex-row items-center justify-between space-y-0 pb-2'>
              <CardTitle className='text-sm font-medium'>Guardrails bảo vệ</CardTitle>
              <IconShieldCheck className='text-muted-foreground h-4 w-4' />
            </CardHeader>
            <CardContent>
              <div className='text-2xl font-bold'>
                {(counts?.guardrail_blocked ?? 0) + (counts?.out_of_scope ?? 0)}
              </div>
              <p className='text-muted-foreground text-xs'>
                {counts?.guardrail_blocked ?? 0} chặn injection · {counts?.out_of_scope ?? 0} ngoài
                phạm vi
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className='flex flex-row items-center justify-between space-y-0 pb-2'>
              <CardTitle className='text-sm font-medium'>GPU Worker & Cache</CardTitle>
              <IconDatabase className='text-muted-foreground h-4 w-4' />
            </CardHeader>
            <CardContent>
              <div className='flex items-center gap-2'>
                <Badge variant={sys?.gpu_worker_status === 'ready' ? 'default' : 'secondary'}>
                  {sys?.gpu_worker_status === 'ready' ? 'GPU Online' : sys?.gpu_worker_status || 'Offline'}
                </Badge>
                <span className='text-sm font-semibold'>{counts?.cache_entries ?? 0} cache</span>
              </div>
              <p className='text-muted-foreground mt-1 text-xs'>
                {counts?.cache_hits ?? 0} cache hits · {sys?.corpus_documents?.toLocaleString('vi-VN') ?? 0}{' '}
                văn bản r9
              </p>
            </CardContent>
          </Card>
        </div>

        <div className='grid grid-cols-1 gap-4 lg:grid-cols-7'>
          <Card className='lg:col-span-4'>
            <CardHeader>
              <CardTitle>Hoạt động 14 ngày gần nhất</CardTitle>
              <CardDescription>
                Phân tách lượt hỏi pháp luật hợp lệ, lượt ngoài phạm vi và lượt Guardrails chặn.
              </CardDescription>
            </CardHeader>
            <CardContent className='h-[300px]'>
              {data?.daily_activity && data.daily_activity.length > 0 ? (
                <ResponsiveContainer width='100%' height='100%'>
                  <BarChart data={data.daily_activity}>
                    <CartesianGrid strokeDasharray='3 3' className='stroke-muted' />
                    <XAxis dataKey='date' tick={{ fontSize: 12 }} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                    <Tooltip />
                    <Bar dataKey='answered' name='Hợp lệ' fill='var(--primary)' radius={[4, 4, 0, 0]} />
                    <Bar dataKey='out_of_scope' name='Ngoài phạm vi' fill='#f59e0b' radius={[4, 4, 0, 0]} />
                    <Bar dataKey='blocked' name='Chặn unsafe' fill='#ef4444' radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className='text-muted-foreground flex h-full items-center justify-center text-sm'>
                  Chưa có dữ liệu biểu đồ theo ngày.
                </div>
              )}
            </CardContent>
          </Card>

          <Card className='lg:col-span-3'>
            <CardHeader className='flex flex-row items-center justify-between'>
              <div>
                <CardTitle>Hội thoại mới nhất</CardTitle>
                <CardDescription>Các phiên hỏi đáp gần đây trên hệ thống.</CardDescription>
              </div>
              <Button variant='ghost' size='sm' render={<Link href='/dashboard/conversations' />}>
                Xem tất cả
              </Button>
            </CardHeader>
            <CardContent className='space-y-3'>
              {(data?.recent_conversations ?? []).length === 0 ? (
                <p className='text-muted-foreground text-sm'>Chưa có cuộc trò chuyện nào.</p>
              ) : (
                data!.recent_conversations.map((conv) => {
                  const st = STATUS_BADGE[conv.last_status] ?? {
                    label: conv.last_status || 'Mới',
                    variant: 'outline' as const
                  };
                  return (
                    <div
                      key={conv.id}
                      className='flex items-start justify-between gap-3 border-b pb-2.5 last:border-b-0 last:pb-0'
                    >
                      <div className='min-w-0 flex-1'>
                        <p className='truncate text-sm font-medium'>{conv.title}</p>
                        <p className='text-muted-foreground truncate text-xs'>
                          {conv.user_email} · {conv.message_count} tin nhắn
                        </p>
                      </div>
                      <Badge variant={st.variant} className='shrink-0 text-[11px]'>
                        {st.label}
                      </Badge>
                    </div>
                  );
                })
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </PageContainer>
  );
}
