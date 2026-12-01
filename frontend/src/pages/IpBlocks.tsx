import { useCallback, useEffect, useState } from 'react'
import { App, Button, Card, Popover, Space, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { MoreOutlined, ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import { api } from '../api'
import { useLayoutMode } from '../layoutMode'

interface IpBlock {
  ip: string
  location: string | null
  attempts: number
  last_attempt_at: string | null
}

function formatTime(value: string | null): string {
  return value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '-'
}

export default function IpBlocks() {
  const { isMobile } = useLayoutMode()
  const { message } = App.useApp()
  const [items, setItems] = useState<IpBlock[]>([])
  const [loading, setLoading] = useState(false)
  // 当前展开「更多」气泡的 IP
  const [openIp, setOpenIp] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.get<{ items: IpBlock[] }>('/api/ip-blocks')
      setItems(data.items)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }, [message])

  useEffect(() => {
    load()
  }, [load])

  const remove = async (ip: string) => {
    try {
      const result = await api.del<{ removed: boolean }>(
        `/api/ip-blocks/${encodeURIComponent(ip)}`,
      )
      if (result.removed) message.success(`已解除 ${ip} 的封禁`)
      else message.warning('该 IP 已不在封禁列表中')
      setOpenIp(null)
      await load()
    } catch (error) {
      message.error(error instanceof Error ? error.message : '移除失败')
    }
  }

  const columns: ColumnsType<IpBlock> = [
    {
      title: 'IP 地址',
      dataIndex: 'ip',
      key: 'ip',
      render: (value: string) => <span style={{ fontFamily: 'monospace' }}>{value}</span>,
    },
    {
      title: '位置',
      dataIndex: 'location',
      key: 'location',
      render: (value: string | null) => value ?? '-',
    },
    {
      title: '操作',
      key: 'action',
      width: 90,
      align: 'center',
      render: (_, record) => (
        <Popover
          trigger="click"
          open={openIp === record.ip}
          onOpenChange={(open) => setOpenIp(open ? record.ip : null)}
          content={
            <div style={{ minWidth: 200 }}>
              <div style={{ marginBottom: 6 }}>尝试次数：{record.attempts}</div>
              <div style={{ marginBottom: 12 }}>
                最后尝试时间：{formatTime(record.last_attempt_at)}
              </div>
              <Button danger size="small" block onClick={() => remove(record.ip)}>
                移除封禁
              </Button>
            </div>
          }
        >
          <Button type="link" size="small" icon={<MoreOutlined />}>
            更多
          </Button>
        </Popover>
      ),
    },
  ]

  return (
    <Card
      title="IP 管理"
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>
            刷新
          </Button>
        </Space>
      }
    >
      <Typography.Paragraph type="secondary" style={{ marginBottom: 12 }}>
        同一 IP 5 分钟内登录失败 5 次会被锁定 24 小时，10 分钟内失败 10 次会被永久锁定。
        点「更多」可查看尝试次数与最后尝试时间，并解除该 IP 的封禁。
      </Typography.Paragraph>
      <Table
        rowKey="ip"
        size={isMobile ? 'small' : 'middle'}
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={false}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: '当前没有被封禁的 IP' }}
      />
    </Card>
  )
}
