'use client';

import PageContainer from '@/components/layout/page-container';
import { useLexiAuth } from '@/components/layout/lexi-auth-provider';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog';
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
  type AdminConversationDetail,
  type AdminConversationRow,
  deleteAdminConversation,
  fetchAdminConversationDetail,
  fetchAdminConversations
} from '@/lib/admin-api';
import { IconEye, IconRefresh, IconTrash } from '@tabler/icons-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

const STATUS_LABEL: Record<string, string> = {
  ANSWERED: 'Đã trả lời',
  PARTIAL: 'Trả lời một phần',
  OUT_OF_SCOPE: 'Ngoài phạm vi',
  BLOCKED_UNSAFE: 'Bị từ chối an toàn',
  PENDING: 'Đang chờ'
};

const STATUS_FILTERS = [
  { value: '', label: 'Tất cả' },
  { value: 'ANSWERED', label: 'Đã trả lời' },
  { value: 'OUT_OF_SCOPE', label: 'Ngoài phạm vi' },
  { value: 'BLOCKED_UNSAFE', label: 'Bị Guardrails chặn' }
];

export default function ConversationsPage() {
  const { csrfToken } = useLexiAuth();
  const [rows, setRows] = useState<AdminConversationRow[]>([]);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<AdminConversationDetail | null>(null);

  const load = useCallback(async (q = '', status = '') => {
    setLoading(true);
    try {
      const data = await fetchAdminConversations({ q, status, limit: 150 });
      setRows(data.conversations);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không tải được danh sách hội thoại');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(query, statusFilter);
  }, [statusFilter, load]);

  const handleInspect = async (convId: string) => {
    try {
      const res = await fetchAdminConversationDetail(convId);
      setSelected(res.conversation);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không tải được chi tiết hội thoại');
    }
  };

  const handleDelete = async (convId: string) => {
    try {
      await deleteAdminConversation(convId, csrfToken);
      toast.success('Đã xóa cuộc trò chuyện');
      if (selected?.id === convId) setSelected(null);
      await load(query, statusFilter);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Không thể xóa cuộc trò chuyện');
    }
  };

  return (
    <PageContainer
      pageTitle='Hội thoại & Kiểm duyệt Guardrails'
      pageDescription='Giám sát toàn bộ lịch sử hỏi đáp, các lượt bị Guardrails chặn và trạng thái nén ngữ cảnh Auto-Compact.'
      pageHeaderAction={
        <Button
          variant='outline'
          size='sm'
          onClick={() => void load(query, statusFilter)}
          disabled={loading}
        >
          <IconRefresh className='mr-1.5 h-4 w-4' />
          Làm mới
        </Button>
      }
    >
      <Card>
        <CardHeader className='flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between'>
          <div className='flex flex-wrap gap-1.5'>
            {STATUS_FILTERS.map((f) => (
              <Button
                key={f.value || 'all'}
                size='sm'
                variant={statusFilter === f.value ? 'default' : 'outline'}
                onClick={() => setStatusFilter(f.value)}
              >
                {f.label}
              </Button>
            ))}
          </div>
          <form
            className='flex gap-2'
            onSubmit={(e) => {
              e.preventDefault();
              void load(query, statusFilter);
            }}
          >
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder='Tìm tiêu đề, câu hỏi, email…'
              className='w-64'
            />
            <Button type='submit' size='sm'>
              Lọc
            </Button>
          </form>
        </CardHeader>
        <CardContent>
          <div className='overflow-x-auto rounded-md border'>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Tiêu đề</TableHead>
                  <TableHead>Người dùng</TableHead>
                  <TableHead>Trạng thái cuối</TableHead>
                  <TableHead className='text-right'>Tin nhắn</TableHead>
                  <TableHead>Cập nhật</TableHead>
                  <TableHead className='text-right'>Thao tác</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6} className='text-muted-foreground py-8 text-center'>
                      {loading ? 'Đang tải…' : 'Không tìm thấy cuộc trò chuyện nào.'}
                    </TableCell>
                  </TableRow>
                ) : (
                  rows.map((row) => (
                    <TableRow key={row.id}>
                      <TableCell className='max-w-[300px]'>
                        <p className='truncate font-medium'>{row.title}</p>
                      </TableCell>
                      <TableCell className='text-xs'>{row.user_email}</TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            row.last_status === 'BLOCKED_UNSAFE'
                              ? 'destructive'
                              : row.last_status === 'OUT_OF_SCOPE'
                                ? 'outline'
                                : 'default'
                          }
                        >
                          {STATUS_LABEL[row.last_status] ?? 'Đã xử lý'}
                        </Badge>
                      </TableCell>
                      <TableCell className='text-right'>{row.message_count}</TableCell>
                      <TableCell className='text-muted-foreground text-xs'>
                        {row.updated_at ? new Date(row.updated_at).toLocaleString('vi-VN') : '—'}
                      </TableCell>
                      <TableCell className='text-right'>
                        <div className='flex justify-end gap-1.5'>
                          <Button
                            size='sm'
                            variant='outline'
                            onClick={() => void handleInspect(row.id)}
                          >
                            <IconEye className='h-4 w-4' />
                          </Button>
                          <Button
                            size='sm'
                            variant='destructive'
                            onClick={() => void handleDelete(row.id)}
                          >
                            <IconTrash className='h-4 w-4' />
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>

      <Dialog open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <DialogContent className='max-h-[82vh] max-w-2xl overflow-y-auto'>
          <DialogHeader>
            <DialogTitle>{selected?.title}</DialogTitle>
            <DialogDescription>
              ID: {selected?.id} · Đã nén tới seq: {selected?.compacted_seq ?? 0}
            </DialogDescription>
          </DialogHeader>
          {selected?.context_summary && (
            <div className='bg-muted rounded-md p-3 text-xs'>
              <p className='mb-1 font-semibold'>Bản tóm tắt Auto-Compact:</p>
              <p className='whitespace-pre-wrap'>{selected.context_summary}</p>
            </div>
          )}
          <div className='space-y-3'>
            {(selected?.messages ?? []).map((m) => (
              <div key={m.id} className='rounded-md border p-3 text-sm'>
                <div className='mb-1 flex items-center justify-between text-xs'>
                  <Badge variant={m.role === 'user' ? 'secondary' : 'default'}>
                    {m.role === 'user' ? 'Người dùng' : 'Lexi'} #{m.seq}
                  </Badge>
                  <span className='text-muted-foreground'>
                    {m.result?.status || ''} {m.result?.guardrail?.rule_id ? `(${m.result.guardrail.rule_id})` : ''}
                  </span>
                </div>
                <p className='whitespace-pre-wrap'>
                  {m.role === 'user' ? m.text : m.result?.answer || '(Không có nội dung)'}
                </p>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </PageContainer>
  );
}
