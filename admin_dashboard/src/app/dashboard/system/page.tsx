'use client';

import PageContainer from '@/components/layout/page-container';
import { useLexiAuth } from '@/components/layout/lexi-auth-provider';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  type AdminOverviewResponse,
  clearAdminCache,
  fetchAdminOverview
} from '@/lib/admin-api';
import { IconRefresh, IconTrash } from '@tabler/icons-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

export default function SystemPage() {
  const { csrfToken } = useLexiAuth();
  const [data, setData] = useState<AdminOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [clearing, setClearing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await fetchAdminOverview());
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không tải được trạng thái hệ thống');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleClearCache = async () => {
    setClearing(true);
    try {
      const res = await clearAdminCache(csrfToken);
      toast.success(`Đã xóa ${res.cleared} mục bộ nhớ đệm QA`);
      await load();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không thể xóa bộ nhớ đệm');
    } finally {
      setClearing(false);
    }
  };

  const sys = data?.system;
  const counts = data?.counts;

  return (
    <PageContainer
      isLoading={loading && !data}
      pageTitle='Hệ thống & Bộ nhớ đệm'
      pageDescription='Thông số runtime Lexi, cấu hình Guardrails, ngưỡng Auto-Compact 200k token và quản lý SQLite QA Cache.'
      pageHeaderAction={
        <Button variant='outline' size='sm' onClick={() => void load()} disabled={loading}>
          <IconRefresh className='mr-1.5 h-4 w-4' />
          Kiểm tra lại
        </Button>
      }
    >
      <div className='grid grid-cols-1 gap-4 md:grid-cols-2'>
        <Card>
          <CardHeader>
            <CardTitle>Kiến trúc & Runtime</CardTitle>
            <CardDescription>Trạng thái kết nối Local Gateway ↔ Kaggle GPU Worker r9.</CardDescription>
          </CardHeader>
          <CardContent className='space-y-2.5 text-sm'>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Chế độ phục vụ</span>
              <span className='font-medium'>
                {sys?.mode === 'LOCAL_GATEWAY_WITH_REMOTE_GPU'
                  ? 'Cổng cục bộ + GPU từ xa'
                  : 'Máy chủ tích hợp'}
              </span>
            </div>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Kaggle GPU Worker</span>
              <Badge variant={sys?.gpu_worker_status === 'ready' ? 'default' : 'secondary'}>
                {sys?.gpu_worker_status === 'ready' ? 'Đang hoạt động' : 'Đang khởi động / Offline'}
              </Badge>
            </div>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Mốc dữ liệu (snapshot)</span>
              <span className='font-medium'>{sys?.snapshot_cutoff || '2026-11-18'}</span>
            </div>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Văn bản pháp luật S3 r9</span>
              <span className='font-medium'>
                {sys?.corpus_documents?.toLocaleString('vi-VN') ?? 0} văn bản
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Guardrails & Ngữ cảnh hội thoại</CardTitle>
            <CardDescription>Chính sách phòng thủ Prompt Injection & Auto-Compact.</CardDescription>
          </CardHeader>
          <CardContent className='space-y-2.5 text-sm'>
            <div className='flex justify-between gap-2'>
              <span className='text-muted-foreground'>Chế độ Guardrails</span>
              <span className='text-right font-medium'>{sys?.guardrails_mode || '—'}</span>
            </div>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Ngưỡng Auto-Compact</span>
              <span className='font-medium'>
                {sys?.auto_compact_trigger_tokens?.toLocaleString('vi-VN')} /{' '}
                {sys?.model_max_context_tokens?.toLocaleString('vi-VN')} token
              </span>
            </div>
            <div className='flex justify-between'>
              <span className='text-muted-foreground'>Cửa sổ lượt giữ nguyên</span>
              <span className='font-medium'>{sys?.recent_window_turns} lượt gần nhất</span>
            </div>
            <div className='flex justify-between gap-2'>
              <span className='text-muted-foreground'>Admin mặc định</span>
              <span className='text-right font-medium'>
                {(sys?.default_admin_emails ?? []).join(', ')}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card className='md:col-span-2'>
          <CardHeader className='flex flex-row items-center justify-between'>
            <div>
              <CardTitle>Bộ nhớ đệm QA (SQLite Cache)</CardTitle>
              <CardDescription>
                Hiện có <strong>{counts?.cache_entries ?? 0}</strong> câu trả lời đang lưu cache (
                {counts?.cache_hits ?? 0} lượt tái sử dụng). Xóa cache khi vừa cập nhật dữ liệu hoặc
                prompt mới.
              </CardDescription>
            </div>
            <Button
              variant='destructive'
              size='sm'
              disabled={clearing || (counts?.cache_entries ?? 0) === 0}
              onClick={() => void handleClearCache()}
            >
              <IconTrash className='mr-1.5 h-4 w-4' />
              {clearing ? 'Đang xóa…' : 'Xóa toàn bộ QA Cache'}
            </Button>
          </CardHeader>
        </Card>
      </div>
    </PageContainer>
  );
}
