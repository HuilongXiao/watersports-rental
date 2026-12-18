import { useEffect, useLayoutEffect, useState, useCallback, useMemo, useRef } from 'react'
import { useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import { App, Button, Card, Checkbox, DatePicker, Form, Input, Modal, Popover, Select, Space, Table, Tabs, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { FilterOutlined, UserOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import type { Dayjs } from 'dayjs'
import { api } from '../api'
import { useAuth } from '../auth'
import { typeColorHex, saveOrdersSnapshot, readOrdersSnapshot, type OrdersSnapshot } from '../utils'
import { useLayoutMode } from '../layoutMode'
import { useSettings } from '../contexts/SettingsContext'
import WeeklyForecast from '../components/WeeklyForecast'
import OrderDetail from './OrderDetail'
import type { Customer, Order, OrderStatus } from '../types'

// 状态展示顺序：进行中 → 预订 → 已完成 → 爽约 → 已取消（与概览“订单分布”配色一致）
const STATUS_OPTIONS: { key: OrderStatus; label: string; color: string }[] = [
  { key: 'in_progress', label: '进行中', color: 'orange' },
  { key: 'active', label: '预订', color: 'green' },
  { key: 'completed', label: '已完成', color: 'blue' },
  { key: 'no_show', label: '爽约', color: 'red' },
  { key: 'cancelled', label: '已取消', color: 'default' },
]
const STATUS_PRIORITY: Record<OrderStatus, number> = {
  in_progress: 0,
  active: 1,
  completed: 2,
  no_show: 3,
  cancelled: 4,
}

// 状态颜色（用于筛选模式下时间列的圆点标记）
const STATUS_HEX: Record<OrderStatus, string> = {
  in_progress: '#fa8c16',
  active: '#52c41a',
  completed: '#1890ff',
  no_show: '#ff4d4f',
  cancelled: '#bfbfbf',
}

// 订单表的一行：普通订单，或时间分隔行（__divider 存该行的半小时刻度标签）
type OrderRow = Order & { __divider?: string }

// 时间分隔行：两侧灰线 + 中间半小时刻度
function TimeDivider({ label }: { label: string }) {
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        color: '#999',
        fontSize: 12,
        lineHeight: '16px',
      }}
    >
      <span style={{ flex: 1, borderTop: '1px solid #d9d9d9' }} />
      <span style={{ whiteSpace: 'nowrap' }}>{label}</span>
      <span style={{ flex: 1, borderTop: '1px solid #d9d9d9' }} />
    </div>
  )
}

// 新建客户弹窗的性别选择（与客户管理页保持一致）
function GenderCheckboxes({
  value,
  onChange,
}: {
  value?: string | null
  onChange?: (value: string | null) => void
}) {
  return (
    <Space>
      <Checkbox
        checked={value === '先生'}
        onChange={(e) => onChange?.(e.target.checked ? '先生' : null)}
      >
        <UserOutlined style={{ color: '#1677ff', marginRight: 4 }} />
        先生
      </Checkbox>
      <Checkbox
        checked={value === '女士'}
        onChange={(e) => onChange?.(e.target.checked ? '女士' : null)}
      >
        <UserOutlined style={{ color: '#f5222d', marginRight: 4 }} />
        女士
      </Checkbox>
    </Space>
  )
}

interface OrderFilter {
  statuses: OrderStatus[]
  customerId: string | null
  day: string | null
  /** 从指定业务日起（含当天）筛选，「未来订单」使用：明天起的所有预订订单 */
  dayFrom: string | null
  specName: string | null
  hasRefund: boolean
}

interface CustomerFormValues {
  name?: string
  gender?: string
  phone?: string
  wechat_nickname?: string
  wechat_id?: string
}

const EMPTY_FILTER: OrderFilter = {
  statuses: [],
  customerId: null,
  day: null,
  dayFrom: null,
  specName: null,
  hasRefund: false,
}

export default function Orders() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { ordersRefreshKey } = useOutletContext<{ ordersRefreshKey: number }>()
  const { message } = App.useApp()
  const { user } = useAuth()
  const { isMobile, isDesktop } = useLayoutMode()
  const { settings } = useSettings()
  const canCreateOrder = Boolean(user?.permissions.create_order)
  const canAddCustomer = canCreateOrder || Boolean(user?.permissions.edit_order)
  // 电脑版：点击左/右栏任意订单行，不再跳转详情，而是在对侧栏位浮出订单详情气泡
  const [peekOrderId, setPeekOrderId] = useState<string | null>(null)
  const [peekFrom, setPeekFrom] = useState<'left' | 'right' | null>(null)
  // 气泡内订单详情底部操作栏的实际高度：内容区按此预留底部空间，
  // 卡片高度随内容自适应，内容结束后直接接上操作栏，不留空隙
  const [peekBarHeight, setPeekBarHeight] = useState(0)
  const handlePeekBarHeight = useCallback((height: number) => setPeekBarHeight(height), [])
  const peekRef = useRef<HTMLDivElement>(null)

  const closePeek = () => {
    setPeekOrderId(null)
    setPeekFrom(null)
  }

  // 点击气泡（含确认气泡、弹窗）以外的区域时自动关闭
  useEffect(() => {
    if (!peekOrderId) return
    const handler = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null
      if (!target) return
      if (peekRef.current?.contains(target)) return
      if (target.closest('.ant-popover, .ant-modal-wrap, .ant-modal-root')) return
      setPeekOrderId(null)
      setPeekFrom(null)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [peekOrderId])
  const [customerModalOpen, setCustomerModalOpen] = useState(false)
  const [customerForm] = Form.useForm<CustomerFormValues>()

  const openCustomerCreate = () => {
    customerForm.setFieldsValue({
      name: '',
      phone: '',
      wechat_nickname: '',
      wechat_id: '',
      gender: undefined,
    })
    setCustomerModalOpen(true)
  }

  // 停留在订单管理页直接新建客户，不跳转客户管理页
  const submitCustomer = async () => {
    const values = await customerForm.validateFields()
    const body = Object.fromEntries(
      Object.entries(values).map(([key, value]) => [
        key,
        typeof value === 'string' && value.trim() ? value.trim() : value || null,
      ]),
    )
    if (!body.name && !body.wechat_nickname) {
      message.warning('请至少填写姓名或微信昵称')
      return
    }
    try {
      const created = await api.post<Customer>('/api/customers', body)
      message.success('客户已创建')
      setCustomerModalOpen(false)
      navigate(`/customers/${created.id}`)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '保存失败')
    }
  }

  const scrollToTop = () => {
    window.scrollTo(0, 0)
    document.querySelector('.ant-layout-content')?.scrollTo(0, 0)
  }

  // ---- 进入详情前保存列表快照（数据 + 滚动位置），返回列表时瞬时恢复 ----
  // 快照按 location.search 存于 sessionStorage（orders:snapshot:*），5 分钟过期。
  // 桌面端滚动容器是 window，移动端是 .ant-layout-content，两者都记录。
  // 回滚：删除本段快照读写、下方 orders 初始化的 snapshotRef、恢复滚动的 effect，
  // 并把 orders useState 恢复为 useState<Order[]>([])、行点击中的 saveSnapshot 调用删除。
  const snapshotRef = useRef<OrdersSnapshot | null>(null)
  const snapshotLoaded = useRef(false)
  if (!snapshotLoaded.current) {
    snapshotLoaded.current = true
    snapshotRef.current = readOrdersSnapshot(window.location.search)
  }
  const restoredScroll = useRef<OrdersSnapshot | null>(snapshotRef.current)

  const saveSnapshot = (list: Order[] = orders) => {
    const content = document.querySelector('.ant-layout-content')
    // 仅保存列表渲染所需的最小字段，避免快照过大
    const items = list.map((o) => ({
      id: o.id,
      order_number: o.order_number,
      status: o.status,
      customer_id: o.customer_id,
      customer_name: o.customer_name,
      customer_wechat_nickname: o.customer_wechat_nickname,
      start_at: o.start_at,
      check_in_at: o.check_in_at,
      note_popup: o.note_popup,
      refund_amount_fen: o.refund_amount_fen,
      items: o.items,
    }))
    saveOrdersSnapshot({
      items,
      pageMeta: { page: currentPage, pageSize: 20 },
      scrollY: window.scrollY,
      contentY: content?.scrollTop ?? 0,
      search: window.location.search,
      ts: Date.now(),
    })
  }

  // ---- URL query params <-> 列表状态（tab/分页/筛选/预订日期）双向同步 ----
  // 回滚：删除本段 URL 读取与下方同步 effect，并把各 useState 恢复为硬编码初始值；
  // 同时删除行点击中的 saveSnapshot 调用与上方快照相关代码。
  const spTab = searchParams.get('tab')
  const spPage = Number(searchParams.get('page') || '0')
  const spDay = searchParams.get('day')
  const urlFilterActive = Boolean(
    searchParams.get('fs') || searchParams.get('fc') || searchParams.get('fd') ||
      searchParams.get('ff') || searchParams.get('fp') || searchParams.get('fr'),
  )

  // 从工作台“订单分布”跳转过来时，URL 携带 status 参数，自动筛选当日该状态订单
  const initialStatus = searchParams.get('status') as OrderStatus | null
  // 命中未过期快照时立即用快照数据渲染（瞬时恢复），后台再拉真实数据刷新
  const [orders, setOrders] = useState<Order[]>(
    () => (snapshotRef.current?.items as Order[] | undefined) ?? [],
  )
  const [loading, setLoading] = useState(false)
  // 桌面端右侧「进行中」栏：独立数据、加载态与分页
  const [inProgressOrders, setInProgressOrders] = useState<Order[]>([])
  const [inProgressLoading, setInProgressLoading] = useState(false)
  const [inProgressPage, setInProgressPage] = useState(1)
  // 首次数据加载完成标记：确保滚动在列表有高度后才恢复
  const firstLoadDone = useRef(false)
  // 并发请求序号：仅最新一次请求的结果/loading 才会生效，避免过期响应覆盖新数据
  // （这正是“tab 已切到预订、内容仍是进行中”的根因）
  const loadSeq = useRef(0)
  const [status, setStatus] = useState<OrderStatus | ''>(() => {
    // 「全部」tab 已移除：筛选结果与旧链接/快照里的 tab=all 统一落到「预订」，
    // 具体内容仍由 filter 决定（filtersActive 优先于 tab）。
    if (spTab === 'in_progress') return 'in_progress'
    return 'active'
  })
  const [filter, setFilter] = useState<OrderFilter>(() => {
    if (urlFilterActive) {
      return {
        statuses: (searchParams.get('fs') || '').split(',').filter(Boolean) as OrderStatus[],
        customerId: searchParams.get('fc'),
        day: searchParams.get('fd'),
        dayFrom: searchParams.get('ff'),
        specName: searchParams.get('fp'),
        hasRefund: searchParams.get('fr') === '1',
      }
    }
    return initialStatus
      ? {
          statuses: [initialStatus],
          customerId: null,
          day: dayjs().format('YYYY-MM-DD'),
          dayFrom: null,
          specName: null,
          hasRefund: false,
        }
      : EMPTY_FILTER
  })
  const [filterOpen, setFilterOpen] = useState(false)
  // 弹窗内的草稿，点击“确认”后才应用
  const [draftStatuses, setDraftStatuses] = useState<OrderStatus[]>([])
  const [draftCustomerId, setDraftCustomerId] = useState<string | null>(null)
  // 弹窗打开时若未应用日期，默认预填当日
  const [draftDay, setDraftDay] = useState<Dayjs | null>(() => dayjs())
  const [draftSpecName, setDraftSpecName] = useState<string | null>(null)
  const [draftHasRefund, setDraftHasRefund] = useState(false)
  const [customerOptions, setCustomerOptions] = useState<Customer[]>([])
  const [specOptions, setSpecOptions] = useState<{ value: string; label: string }[]>([])
  // 「搜索客户」气泡：按微信昵称 / 姓名 / 微信ID / 电话 搜索
  const [customerSearchOpen, setCustomerSearchOpen] = useState(false)
  const [searchNickname, setSearchNickname] = useState('')
  const [searchName, setSearchName] = useState('')
  const [searchWechatId, setSearchWechatId] = useState('')
  const [searchPhone, setSearchPhone] = useState('')
  const [searchResults, setSearchResults] = useState<Customer[]>([])
  const [searching, setSearching] = useState(false)
  const customerSearchTimer = useRef<number | null>(null)
  const customerFilterSelectRef = useRef<any>(null)
  const [currentPage, setCurrentPage] = useState(() => (spPage > 0 ? spPage : 1))
  // 预订 tab 可翻日期查看，默认今天；- 号在所选日期 ≤ 今天时禁用（过去的日子无预订订单）
  const [bookingDay, setBookingDay] = useState(() => (spDay ? dayjs(spDay) : dayjs()))

  const filtersActive = Boolean(
    filter.statuses.length > 0 ||
      filter.customerId ||
      filter.day ||
      filter.dayFrom ||
      filter.specName ||
      filter.hasRefund,
  )

  // 状态 -> URL query params 同步（replace 避免产生大量历史条目）
  useEffect(() => {
    const next = new URLSearchParams()
    if (filtersActive) {
      if (filter.statuses.length) next.set('fs', filter.statuses.join(','))
      if (filter.customerId) next.set('fc', filter.customerId)
      if (filter.day) next.set('fd', filter.day)
      if (filter.dayFrom) next.set('ff', filter.dayFrom)
      if (filter.specName) next.set('fp', filter.specName)
      if (filter.hasRefund) next.set('fr', '1')
      next.set('tab', status || 'active')
    } else {
      next.set('tab', status || 'active')
      if (status === 'active' || status === '') next.set('day', bookingDay.format('YYYY-MM-DD'))
    }
    if (currentPage > 1) next.set('page', String(currentPage))
    setSearchParams(next, { replace: true })
  }, [status, filter, filtersActive, bookingDay, currentPage, setSearchParams])

  // 恢复滚动：用 useLayoutEffect 在浏览器绘制前同步定位，
  // 避免先画出列表顶部、再跳到离开时的位置（会看到一次屏闪）。
  // 命中快照时数据首帧已渲染；无快照时等首次数据加载完成（loading 变 false 的同一次提交已渲染列表）。
  useLayoutEffect(() => {
    const snap = restoredScroll.current
    if (!snap) return
    if (!snapshotRef.current && (!firstLoadDone.current || loading)) return
    restoredScroll.current = null
    window.scrollTo(0, snap.scrollY)
    document.querySelector('.ant-layout-content')?.scrollTo(0, snap.contentY)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading])

  const load = useCallback(async () => {
    // 桌面端左右两栏并排：左栏固定为「预订」，右栏固定为「进行中」
    const leftStatus: OrderStatus | '' = isDesktop ? 'active' : status
    // 并发保护：记录本次请求序号，只有最新请求才会写入结果与 loading 状态
    const reqId = ++loadSeq.current
    // 快照已命中且 orders 有数据时，静默后台刷新——不遮罩已渲染的列表
    const silentRefresh = Boolean(snapshotRef.current) && orders.length > 0
    if (!silentRefresh) setLoading(true)
    try {
      const params = new URLSearchParams()
      if (filtersActive) {
        // 「未来订单」按起点日期筛选，其余按具体某一天筛选（两者互斥）
        if (filter.dayFrom) {
          params.set('business_day_from', filter.dayFrom)
        } else if (filter.day) {
          params.set('business_day', filter.day)
        }
        // 筛选里未勾选状态时不传 statuses：不限制状态，展示全部状态
        // （预订/进行中/已完成/爽约/取消）；勾选了状态才按所选状态请求。
        // 注意：两个 tab 的“默认订单库”仍只加载预订+进行中，见下方 else 分支。
        if (filter.statuses.length > 0) params.set('statuses', filter.statuses.join(','))
      } else {
        params.set('status', leftStatus || 'active')
        if (leftStatus === 'in_progress') {
          // 进行中 tab 只显示今天的订单
          params.set('business_day', dayjs().format('YYYY-MM-DD'))
        } else {
          // 预订 tab 按所选日期查看当日预订订单
          params.set('business_day', bookingDay.format('YYYY-MM-DD'))
        }
      }
      let result = await api.get<Order[]>(`/api/orders?${params.toString()}`)
      // 期间已发出更新的请求：丢弃本次过期响应，不覆盖界面（否则会出现 tab 与内容不一致）
      if (reqId !== loadSeq.current) return
      if (filtersActive) {
        if (filter.statuses.length > 0) {
          result = result.filter((o) => filter.statuses.includes(o.status))
        }
        if (filter.customerId) {
          result = result.filter((o) => o.customer_id === filter.customerId)
        }
        if (filter.specName) {
          // 订单包含该器材即命中（如订单有休1和竞2，搜休1或竞2都显示）
          result = result.filter((o) =>
            o.items.some((item) => item.equipment_spec_name === filter.specName),
          )
        }
        if (filter.hasRefund) {
          // 有退款：支付调整项中存在负金额（数量 -1 的退款记录）
          result = result.filter((o) => (o.refund_amount_fen ?? 0) < 0)
        }
        if (filter.customerId) {
          // 按客户筛选时按状态由前到后排序：进行中→预订→已完成→爽约→已取消
          result = result.sort((a, b) => {
            const byStatus = STATUS_PRIORITY[a.status] - STATUS_PRIORITY[b.status]
            if (byStatus !== 0) return byStatus
            return dayjs(a.start_at).valueOf() - dayjs(b.start_at).valueOf()
          })
        } else if (filter.statuses.length === 1) {
          // 工作台跳转过来的单状态筛选：进行中按签到时间排序，其余按开始时间
          if (filter.statuses[0] === 'in_progress') {
            result = result.sort(
              (a, b) => dayjs(a.check_in_at ?? a.start_at).valueOf() - dayjs(b.check_in_at ?? b.start_at).valueOf(),
            )
          } else {
            result = result.sort(
              (a, b) => dayjs(a.start_at).valueOf() - dayjs(b.start_at).valueOf(),
            )
          }
        }
      } else if (leftStatus === 'in_progress') {
        // “进行中”tab 按签到时间先后排序（无签到时间回退开始时间），早的在前
        result = result.sort(
          (a, b) => dayjs(a.check_in_at ?? a.start_at).valueOf() - dayjs(b.check_in_at ?? b.start_at).valueOf(),
        )
      }
      setOrders(result)

      // 桌面端右栏「进行中」：固定展示今天进行中的订单，不受筛选条件影响
      if (isDesktop) {
        setInProgressLoading(true)
        try {
          const p2 = new URLSearchParams()
          p2.set('status', 'in_progress')
          p2.set('business_day', dayjs().format('YYYY-MM-DD'))
          let result2 = await api.get<Order[]>(`/api/orders?${p2.toString()}`)
          // 并发保护：过期响应直接丢弃
          if (reqId !== loadSeq.current) return
          // 按签到时间先后排序（无签到时间回退开始时间）
          result2 = result2.sort(
            (a, b) => dayjs(a.check_in_at ?? a.start_at).valueOf() - dayjs(b.check_in_at ?? b.start_at).valueOf(),
          )
          setInProgressOrders(result2)
        } catch {
          // 右栏加载失败不影响左栏，保留原有内容
        } finally {
          if (reqId === loadSeq.current) setInProgressLoading(false)
        }
      }
    } catch (error) {
      // 过期请求的错误同样忽略（例如被后续请求取代）
      if (reqId !== loadSeq.current) return
      message.error(error instanceof Error ? error.message : '加载失败')
    } finally {
      // 仅最新请求负责结束 loading，避免旧请求提前关闭遮罩
      if (reqId === loadSeq.current) {
        firstLoadDone.current = true
        setLoading(false)
      }
    }
  }, [status, filter, filtersActive, bookingDay, message, isDesktop])

  const searchCustomers = useCallback(async (q: string) => {
    const params = new URLSearchParams()
    if (q) params.set('q', q)
    try {
      const result = await api.get<Customer[]>(`/api/customers?${params.toString()}`)
      setCustomerOptions(result.slice(0, 20))
    } catch {
      // 静默失败：保留现有选项
    }
  }, [])

  // 「搜索客户」：按微信昵称 / 姓名 / 微信ID / 电话 组合筛选
  const runCustomerSearch = async () => {
    const nickname = searchNickname.trim()
    const name = searchName.trim()
    const wechatId = searchWechatId.trim()
    const phone = searchPhone.trim()
    if (!nickname && !name && !wechatId && !phone) {
      message.warning('请至少填写一个搜索条件')
      return
    }
    setSearching(true)
    try {
      // 接口支持跨字段模糊匹配：先用任一条件取候选，再按各维度精确过滤
      const q = nickname || name || wechatId || phone
      const result = await api.get<Customer[]>(
        `/api/customers?q=${encodeURIComponent(q)}`,
      )
      const filtered = result.filter(
        (c) =>
          (!nickname || (c.wechat_nickname ?? '').includes(nickname)) &&
          (!name || (c.name ?? '').includes(name)) &&
          (!wechatId || (c.wechat_id ?? '').includes(wechatId)) &&
          (!phone || (c.phone ?? '').includes(phone)),
      )
      setSearchResults(filtered.slice(0, 20))
    } catch (error) {
      message.error(error instanceof Error ? error.message : '搜索失败')
    } finally {
      setSearching(false)
    }
  }

  const loadSpecOptions = useCallback(async () => {
    try {
      const catalog = await api.get<{
        equipment: { name: string; is_active: boolean }[]
      }>('/api/catalog')
      // 平铺所有规格名称：启用的在前（按名称排序），已禁用的排最后
      const active = catalog.equipment
        .filter((s) => s.is_active)
        .map((s) => s.name)
        .sort((a, b) => a.localeCompare(b, 'zh'))
      const inactive = catalog.equipment
        .filter((s) => !s.is_active)
        .map((s) => s.name)
        .sort((a, b) => a.localeCompare(b, 'zh'))
      const names = [...new Set([...active, ...inactive])]
      setSpecOptions(names.map((n) => ({ value: n, label: n })))
    } catch {
      // 静默失败
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    loadSpecOptions()
  }, [loadSpecOptions])

  // 决定默认展示的 tab：当日既没有「预订」、又有「进行中」订单时，直接展示「进行中」；
  // 其余情况（有预订，或两者都没有）仍展示「预订」。
  const resolveDefaultTab = useCallback(async (): Promise<OrderStatus> => {
    const today = dayjs().format('YYYY-MM-DD')
    try {
      const [activeList, inProgressList] = await Promise.all([
        api.get<Order[]>(`/api/orders?status=active&business_day=${today}`),
        api.get<Order[]>(`/api/orders?status=in_progress&business_day=${today}`),
      ])
      return activeList.length === 0 && inProgressList.length > 0 ? 'in_progress' : 'active'
    } catch {
      // 接口失败时按原规则展示「预订」
      return 'active'
    }
  }, [])

  // 点击“订单管理”菜单刷新：重置 tab、清除筛选、回到顶部
  const prevRefreshKey = useRef(ordersRefreshKey)
  useEffect(() => {
    if (ordersRefreshKey !== prevRefreshKey.current) {
      prevRefreshKey.current = ordersRefreshKey
      setFilter(EMPTY_FILTER)
      setCurrentPage(1)
      setBookingDay(dayjs())
      scrollToTop()
      resolveDefaultTab().then((tab) => setStatus(tab))
      return
    }
    // 首次进入且没有 URL 指定 tab / 筛选 / 列表快照时，也按同样规则决定默认 tab
    if (!spTab && !urlFilterActive && !snapshotRef.current) {
      resolveDefaultTab().then((tab) => setStatus(tab))
    }
  }, [ordersRefreshKey, resolveDefaultTab, spTab, urlFilterActive])

  const openFilterPopover = () => {
    setDraftStatuses(filter.statuses)
    setDraftCustomerId(filter.customerId)
    // 打开弹窗时若未应用过日期，默认预填当日；
    // 「未来订单」是按起点筛选，日期框保持为空
    setDraftDay(filter.day ? dayjs(filter.day) : filter.dayFrom ? null : dayjs())
    setDraftSpecName(filter.specName)
    setDraftHasRefund(filter.hasRefund)
    if (customerOptions.length === 0) searchCustomers('')
    setFilterOpen(true)
  }

  const applyFilter = () => {
    setFilter({
      statuses: draftStatuses,
      customerId: draftCustomerId,
      day: draftDay ? draftDay.format('YYYY-MM-DD') : null,
      dayFrom: null,
      specName: draftSpecName,
      hasRefund: draftHasRefund,
    })
    setFilterOpen(false)
    // 「全部」tab 已移除：筛选结果留在当前 tab 展示
    setStatus(status || 'active')
    setCurrentPage(1)
    scrollToTop()
  }

  // 「未来订单」：一键筛选「明天起、状态为预订」的订单
  const applyFutureOrders = () => {
    const tomorrow = dayjs().add(1, 'day').format('YYYY-MM-DD')
    setFilter({
      statuses: ['active'],
      customerId: null,
      day: null,
      dayFrom: tomorrow,
      specName: null,
      hasRefund: false,
    })
    // 同步弹窗草稿，避免下次打开时残留旧条件
    setDraftStatuses(['active'])
    setDraftCustomerId(null)
    setDraftDay(null)
    setDraftSpecName(null)
    setDraftHasRefund(false)
    setStatus(status || 'active')
    setFilterOpen(false)
    setCurrentPage(1)
    scrollToTop()
  }

  const clearFilter = () => {
    setFilter(EMPTY_FILTER)
    setDraftStatuses([])
    setDraftCustomerId(null)
    setDraftDay(null)
    setDraftSpecName(null)
    setDraftHasRefund(false)
    // 不关闭筛选弹窗，用户可继续选择或直接点"确认"
    setCurrentPage(1)
  }

  const onCustomerSearch = (q: string) => {
    if (customerSearchTimer.current) window.clearTimeout(customerSearchTimer.current)
    customerSearchTimer.current = window.setTimeout(() => searchCustomers(q), 300)
  }

  // 手机端点击客户区域：复制该订单客户的微信昵称全部内容到剪贴板。
  // http 局域网环境下 navigator.clipboard 不可用，回退到 execCommand 方案。
  const copyCustomerName = async (name: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(name)
      } else {
        const textarea = document.createElement('textarea')
        textarea.value = name
        textarea.style.position = 'fixed'
        textarea.style.opacity = '0'
        document.body.appendChild(textarea)
        textarea.select()
        document.execCommand('copy')
        document.body.removeChild(textarea)
      }
      message.success(`复制${name}成功`)
    } catch {
      message.error('复制失败')
    }
  }

  // 手机端行最大行数 = max(时间列行数, 项目列船型数, 1)
  // "全部"Tab（含筛选）时间列双行 → 2；其余Tab单行 → 1
  const getRowMaxLines = (record: Order, paneStatus: OrderStatus | '') => {
    // "全部"Tab（含筛选）时间列双行 → 2；其余Tab单行 → 1
    const timeLines = filtersActive || paneStatus === '' ? 2 : 1
    const eqCount = record.items.filter((i) => i.equipment_spec_name).length
    return Math.max(timeLines, eqCount, 1)
  }

  const bookingHeader = (compact: boolean) => {
    const btnStyle = compact
      ? { width: 18, height: 18, padding: 0, minWidth: 18, fontSize: 11, lineHeight: '18px' }
      : { width: 22, height: 22, padding: 0 }
    const dateMin = compact ? 36 : 48
    return (
      <Space size={compact ? 2 : 4}>
        <Button
          size="small"
          style={btnStyle}
          disabled={bookingDay.isSame(dayjs(), 'day')}
          onClick={(e) => {
            e.stopPropagation()
            setBookingDay((d) => d.subtract(1, 'day'))
            setCurrentPage(1)
          }}
        >
          −
        </Button>
        <span style={{ minWidth: dateMin, textAlign: 'center' }}>
          {bookingDay.format('MM-DD')}
        </span>
        <Button
          size="small"
          style={btnStyle}
          onClick={(e) => {
            e.stopPropagation()
            setBookingDay((d) => d.add(1, 'day'))
            setCurrentPage(1)
          }}
        >
          +
        </Button>
      </Space>
    )
  }

  // 预订栏：按整点插入时间分隔行；同一小时内订单超过 5 个时再补一条半点分隔行
  const buildRows = (list: Order[], withDividers: boolean) => {
    if (!withDividers) {
      return { tableRows: list as OrderRow[], noRowBorderIds: new Set<string>() }
    }
    const rows: OrderRow[] = []
    // 分隔行及它上面那一行都要去掉表格默认的底边线，只留分隔行自己的时间线
    const noRowBorderIds = new Set<string>()
    // 先统计每个整点小时的订单数，超过 5 个才需要半点分隔线
    const hourCounts = new Map<string, number>()
    list.forEach((o) => {
      const key = dayjs(o.start_at).format('YYYY-MM-DD HH')
      hourCounts.set(key, (hourCounts.get(key) ?? 0) + 1)
    })
    let prevHourKey = ''
    let prevHalf = -1
    let prevOrderId = ''
    list.forEach((o) => {
      const d = dayjs(o.start_at)
      const half = d.minute() < 30 ? 0 : 30
      const hourKey = d.format('YYYY-MM-DD HH')
      // 换小时 → 插入整点分隔线；同一小时且订单数 > 5 → 插入半点分隔线
      let label = ''
      if (prevHourKey && hourKey !== prevHourKey) {
        label = d.minute(0).format('HH:mm')
      } else if (prevHourKey && half === 30 && prevHalf === 0 && (hourCounts.get(hourKey) ?? 0) > 5) {
        label = d.minute(30).format('HH:mm')
      }
      if (label) {
        const dividerId = `divider-${o.id}`
        rows.push({ ...o, id: dividerId, __divider: label })
        noRowBorderIds.add(dividerId)
        if (prevOrderId) noRowBorderIds.add(prevOrderId)
      }
      prevHourKey = hourKey
      prevHalf = half
      prevOrderId = o.id
      rows.push(o)
    })
    return { tableRows: rows, noRowBorderIds }
  }

  // 桌面端「项目」列宽按实际项目名取最小可用宽度：中文按 14px、半角按 8px 估算，
  // 再加「* 数量」与单元格左右内边距，保证 4 字名称（如「带队教练」）也在一行内显示
  const projectColWidth = useMemo(() => {
    if (isMobile) return 68
    const names = [...orders, ...inProgressOrders].flatMap((order) =>
      order.items.map((item) => item.equipment_spec_name ?? item.sale_item_name ?? '—'),
    )
    const textWidth = names.reduce((max, name) => {
      const width = Array.from(name).reduce(
        (sum, ch) => sum + (/[\x00-\x7F]/.test(ch) ? 8 : 14),
        0,
      )
      return Math.max(max, width + 22)
    }, 0)
    return Math.max(96, 32 + textWidth)
  }, [isMobile, orders, inProgressOrders])

  // 时间列宽度：筛选状态下单元格需同时容纳「状态标签 + 日期 + 时间」，
  // 桌面端加宽到能一行显示（宽度不足时仍允许整体换行）
  const timeColWidth = isMobile ? 92 : filtersActive ? 168 : 140

  // 列定义按栏位参数化：预订栏显示日期切换表头，进行中栏显示签到时间
  const buildColumns = (paneStatus: OrderStatus | ''): ColumnsType<OrderRow> => [
    {
      title: '客户',
      // 表头居中，内容仍靠左
      onHeaderCell: () => ({ style: { textAlign: 'center' as const } }),
      // 桌面端：中间「日期」列固定宽度、「项目」列固定最小可用宽度，
      // 宽度不足时只压缩客户列，日期与项目内容不换行
      width: isMobile
        ? undefined
        : `calc(100% - ${timeColWidth}px - ${projectColWidth}px)`,
      render: (_, record) => {
        // 时间分隔行：colSpan 铺满整行，只在本列渲染
        if (record.__divider) {
          return {
            children: <TimeDivider label={record.__divider} />,
            props: { colSpan: 3, style: { padding: '2px 4px' } },
          }
        }
        const name = record.customer_wechat_nickname || record.customer_name || '游客'
        // 勾选备注弹窗的订单，客户名用红色显示以示提醒
        const content = record.note_popup ? (
          <span style={{ color: '#cf1322' }}>{name}</span>
        ) : (
          name
        )
        if (!isMobile) return content
        // 手机版：CSS line-clamp 截断至行高允许的最大行数，点击复制
        const maxLines = getRowMaxLines(record, paneStatus)
        return (
          <div
            onClick={(e) => {
              e.stopPropagation()
              copyCustomerName(name)
            }}
            style={{
              display: '-webkit-box',
              WebkitLineClamp: maxLines,
              WebkitBoxOrient: 'vertical' as any,
              overflow: 'hidden',
              wordBreak: 'break-all',
              cursor: 'pointer',
            }}
          >
            {content}
          </div>
        )
      },
    },
    {
      title:
        !filtersActive && paneStatus === 'in_progress'
          ? '签到时间'
          : !filtersActive && paneStatus === 'active'
            ? bookingHeader(isMobile)
            : '开始时间',
      dataIndex: 'start_at',
      align: 'center',
      // 桌面端固定宽度（筛选时加宽以一行放下「状态 + 日期 + 时间」），优先于两侧列
      width: timeColWidth,
      onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' as const } }),
      render: (value: string, record) => {
        // 时间分隔行已由首列铺满，本列不再渲染
        if (record.__divider) return { children: null, props: { colSpan: 0 } }
        const isTodayTab = paneStatus === 'active' || paneStatus === 'in_progress'
        const source = record.check_in_at ?? value
        // 预订订单迟到 30 分钟以上 → 时间标红
        const isLate =
          record.status === 'active' &&
          dayjs().diff(dayjs(record.start_at), 'minute', true) > 30
        // 进行中：用户取消过系统自动完成，且使用已超过 2 小时 → 签到时间标红
        const overdueCancelled =
          paneStatus === 'in_progress' &&
          record.auto_complete_disabled &&
          record.check_in_at !== null &&
          dayjs().diff(dayjs(record.check_in_at), 'minute', true) > 120
        // 进行中：关闭自动完成时，签到后使用时长超过默认订单时长 → 签到时间标红
        const overdueDefaultDuration =
          paneStatus === 'in_progress' &&
          !settings.auto_complete_enabled &&
          record.check_in_at !== null &&
          dayjs().diff(dayjs(record.check_in_at), 'minute', true) >
            settings.default_order_duration_minutes
        const timeStyle =
          isLate || overdueCancelled || overdueDefaultDuration ? { color: '#cf1322' } : undefined

        // --- 桌面端 ---
        if (!isMobile) {
          const dateStr = dayjs(source).format('MM-DD')
          const timeStr = dayjs(source).format('HH:mm')
          if (filtersActive) {
            const meta = STATUS_OPTIONS.find((s) => s.key === record.status)
            return (
              // 允许换行时分段居中：每行（标签+日期 / 时间）各自居中对齐，避免左对齐错位
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  justifyContent: 'center',
                  alignItems: 'center',
                  gap: 4,
                }}
              >
                <Tag color={meta?.color} style={{ margin: 0, fontSize: 12, lineHeight: '18px' }}>
                  {meta?.label ?? record.status}
                </Tag>
                {/* 日期与时间各自不拆分；列宽不够时允许整体换到第二行 */}
                <span style={{ ...timeStyle, whiteSpace: 'nowrap' }}>{dateStr}</span>
                <span style={{ ...timeStyle, whiteSpace: 'nowrap' }}>{timeStr}</span>
              </div>
            )
          }
          const time = dayjs(source).format(!filtersActive && isTodayTab ? 'HH:mm' : 'MM-DD HH:mm')
          return <span style={{ ...timeStyle, whiteSpace: 'nowrap' }}>{time}</span>
        }

        // --- 手机端 ---
        // "全部"Tab（含筛选）：双行（日期 / 时间），筛选时附状态圆点
        if (filtersActive || paneStatus === '') {
          const dateStr = dayjs(source).format('MM-DD')
          const timeStr = dayjs(source).format('HH:mm')
          return (
            <div>
              <div style={timeStyle}>
                {filtersActive && (
                  <span
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: '50%',
                      background: STATUS_HEX[record.status] || '#999',
                      display: 'inline-block',
                      marginRight: 3,
                      verticalAlign: 'middle',
                    }}
                  />
                )}
                {dateStr}
              </div>
              <div style={timeStyle}>{timeStr}</div>
            </div>
          )
        }
        // 预订/进行中 Tab：单行 HH:mm
        return <span style={timeStyle}>{dayjs(source).format('HH:mm')}</span>
      },
    },
    {
      title: '项目',
      align: 'center',
      // 按实际项目名计算最小可用宽度（不随页面变宽），保证「名称 + 数量」一行显示
      width: projectColWidth,
      onCell: () => (isMobile ? {} : { style: { whiteSpace: 'nowrap' as const } }),
      render: (_, record) => {
        // 时间分隔行已由首列铺满，本列不再渲染
        if (record.__divider) return { children: null, props: { colSpan: 0 } }
        const eqItems = record.items.filter((i) => i.equipment_spec_name)
        if (!isMobile) {
          // 桌面端：显示所有项目（船型+销售），保持原格式
          return record.items.map((item, i) => {
            const name = item.equipment_spec_name ?? item.sale_item_name ?? '—'
            const color = item.equipment_type_color
              ? typeColorHex(item.equipment_type_color)
              : undefined
            return (
              <div key={item.id ?? i}>
                <span style={color ? { color } : undefined}>{name}</span>
                <span> * {item.quantity}</span>
              </div>
            )
          })
        }
        // 手机端：仅显示船型，紧凑格式 "休闲*1"，每条独占一行不拆分
        return eqItems.map((item, i) => {
          const name = item.equipment_spec_name!
          const color = item.equipment_type_color
            ? typeColorHex(item.equipment_type_color)
            : undefined
          return (
            <div key={item.id ?? i} style={{ whiteSpace: 'nowrap' }}>
              <span style={color ? { color } : undefined}>{name}</span>
              <span>*{item.quantity}</span>
            </div>
          )
        })
      },
    },
  ]

  // 左栏：桌面端固定为「预订」，手机版跟随 Tabs 的当前状态
  const paneStatus: OrderStatus | '' = isDesktop ? 'active' : status
  const leftColumns = buildColumns(paneStatus)
  const {
    tableRows,
    noRowBorderIds,
  } = buildRows(orders, !filtersActive && paneStatus === 'active')
  // 右栏：桌面端「进行中」，不插入时间分隔行
  const rightColumns = buildColumns('in_progress')
  const rightRows = buildRows(inProgressOrders, false).tableRows

  const filterContent = (
    // 宽度随屏幕收缩（气泡右对齐按钮，过宽会让左侧超出手机屏幕）
    <div style={{ width: 'min(300px, calc(100vw - 56px))', display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>订单状态</div>
        <Space wrap size={[8, 8]}>
          {STATUS_OPTIONS.map((s) => {
            const selected = draftStatuses.includes(s.key)
            return (
              <Tag
                key={s.key}
                color={s.color}
                style={{
                  cursor: 'pointer',
                  margin: 0,
                  padding: '3px 10px',
                  fontSize: 13,
                  opacity: selected ? 1 : 0.38,
                  border: selected ? undefined : '1px dashed #d9d9d9',
                }}
                onClick={() =>
                  setDraftStatuses(
                    selected
                      ? draftStatuses.filter((k) => k !== s.key)
                      : [...draftStatuses, s.key],
                  )
                }
              >
                {s.label}
              </Tag>
            )
          })}
          {/* “有退款”不是订单状态，只是附加过滤条件，可与状态多选叠加 */}
          <Tag
            color="volcano"
            style={{
              cursor: 'pointer',
              margin: 0,
              padding: '3px 10px',
              fontSize: 13,
              opacity: draftHasRefund ? 1 : 0.38,
              border: draftHasRefund ? undefined : '1px dashed #d9d9d9',
            }}
            onClick={() => setDraftHasRefund(!draftHasRefund)}
          >
            有退款
          </Tag>
        </Space>
        <div style={{ marginTop: 4, fontSize: 12, color: '#999' }}>
          不选则显示全部状态
        </div>
      </div>
      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>按客户筛选</div>
        <Select
          ref={customerFilterSelectRef}
          showSearch
          allowClear
          placeholder="输入客户名称搜索"
          style={{ width: '100%' }}
          value={draftCustomerId}
          filterOption={false}
          onSearch={onCustomerSearch}
          onChange={(value) => {
            setDraftCustomerId(value ?? null)
            // 选定客户后收起手机键盘
            setTimeout(() => customerFilterSelectRef.current?.blur(), 0)
          }}
          onClear={() => setDraftCustomerId(null)}
          options={customerOptions.map((c) => ({
            value: c.id,
            label: c.wechat_nickname || c.name || '游客',
          }))}
        />
      </div>
      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>按器材筛选</div>
        <Select
          allowClear
          placeholder="选择器材规格"
          style={{ width: '100%' }}
          value={draftSpecName}
          onChange={(value) => setDraftSpecName(value ?? null)}
          onClear={() => setDraftSpecName(null)}
          options={specOptions}
        />
        <div style={{ marginTop: 4, fontSize: 12, color: '#999' }}>
          订单包含所选器材即显示
        </div>
      </div>
      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>按业务日期筛选</div>
        <DatePicker
          value={draftDay}
          onChange={(value) => setDraftDay(value)}
          allowClear
          // 日期显示：手机版两位数年份，桌面版完整年份
          format={isMobile ? 'YY-MM-DD' : 'YYYY-MM-DD'}
          // 手机版：输入框只读，点击仅弹出日历，避免弹出系统键盘
          inputReadOnly={isMobile}
          style={{ width: '100%' }}
        />
      </div>
      <Space style={{ justifyContent: 'flex-end' }}>
        <Button onClick={applyFutureOrders}>未来订单</Button>
        <Button onClick={clearFilter}>清除</Button>
        <Button type="primary" onClick={applyFilter}>
          确认
        </Button>
      </Space>
    </div>
  )

  const customerSearchContent = (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8, width: 'min(280px, calc(100vw - 56px))' }}>
      <Input
        placeholder="微信昵称"
        value={searchNickname}
        allowClear
        onChange={(e) => setSearchNickname(e.target.value)}
        onPressEnter={runCustomerSearch}
      />
      <Input
        placeholder="姓名"
        value={searchName}
        allowClear
        onChange={(e) => setSearchName(e.target.value)}
        onPressEnter={runCustomerSearch}
      />
      <Input
        placeholder="微信ID"
        value={searchWechatId}
        allowClear
        onChange={(e) => setSearchWechatId(e.target.value)}
        onPressEnter={runCustomerSearch}
      />
      <Input
        placeholder="电话"
        type="tel"
        inputMode="tel"
        value={searchPhone}
        allowClear
        onChange={(e) => setSearchPhone(e.target.value)}
        onPressEnter={runCustomerSearch}
      />
      <Button type="primary" block loading={searching} onClick={runCustomerSearch}>
        搜索
      </Button>
      {canAddCustomer && (
        <Button
          block
          onClick={() => {
            setCustomerSearchOpen(false)
            openCustomerCreate()
          }}
        >
          新建客户
        </Button>
      )}
      {searchResults.length > 0 && (
        <div style={{ maxHeight: 260, overflowY: 'auto', borderTop: '1px solid #f0f0f0' }}>
          {searchResults.map((c) => {
            const primary =
              c.wechat_nickname?.trim() || `${c.name ?? ''}${c.gender ?? ''}` || '游客'
            const secondary = [
              c.name ? `${c.name}${c.gender ?? ''}` : '',
              c.wechat_id ? `微信ID：${c.wechat_id}` : '',
              c.phone ? `电话：${c.phone}` : '',
            ]
              .filter(Boolean)
              .join(' / ')
            return (
              <Button
                key={c.id}
                type="text"
                block
                style={{ textAlign: 'left', height: 'auto', padding: '6px 4px' }}
                onClick={() => {
                  setCustomerSearchOpen(false)
                  navigate(`/customers/${c.id}`)
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <UserOutlined
                    style={{
                      color:
                        c.gender === '先生'
                          ? '#1677ff'
                          : c.gender === '女士'
                            ? '#f5222d'
                            : '#bfbfbf',
                    }}
                  />
                  <div style={{ fontWeight: 500 }}>{primary}</div>
                </div>
                {secondary && (
                  <div style={{ fontSize: 12, color: '#888' }}>{secondary}</div>
                )}
              </Button>
            )
          })}
        </div>
      )}
    </div>
  )

  return (
    <Card
      title="订单管理"
      extra={
        <Space wrap>
          {/* 电脑版：刷新按钮移到右上角（原中线的刷新按钮已移除） */}
          {isDesktop && (
            <Button
              loading={loading || inProgressLoading}
              onClick={() => {
                setCurrentPage(1)
                setInProgressPage(1)
                load()
              }}
            >
              刷新
            </Button>
          )}
          <Popover
            content={customerSearchContent}
            trigger="click"
            open={customerSearchOpen}
            onOpenChange={setCustomerSearchOpen}
            // 手机端按钮位于标题行左侧，右对齐会让气泡左侧超出屏幕；居中更稳
            placement="bottom"
            overlayStyle={{ maxWidth: 'calc(100vw - 16px)' }}
          >
            <Button>搜索客户</Button>
          </Popover>
          {/* 电脑版才显示“新建订单”入口，手机版隐藏 */}
          {isDesktop && canCreateOrder && (
            <Button type="primary" onClick={() => navigate('/orders/new')}>
              新建订单
            </Button>
          )}
          <Popover
            content={filterContent}
            trigger="click"
            open={filterOpen}
            onOpenChange={setFilterOpen}
            placement="bottom"
            overlayStyle={{ maxWidth: 'calc(100vw - 16px)' }}
          >
            <Button type={filtersActive ? 'primary' : 'default'} icon={<FilterOutlined />}>
              筛选
            </Button>
          </Popover>
        </Space>
      }
    >
      {isDesktop ? (
        // 电脑网页版：预订 / 进行中左右并排，各占一半宽度，表头处于同一行
        <div style={{ position: 'relative', display: 'flex', alignItems: 'flex-start', gap: 16 }}>
          <div style={{ flex: '1 1 0', minWidth: 0 }}>
            <div
              style={{
                fontSize: 15,
                fontWeight: 600,
                textAlign: 'center',
                marginBottom: 10,
                letterSpacing: 1,
              }}
            >
              预订
            </div>
            <Table
              className="orders-table"
              rowClassName={(record) =>
                noRowBorderIds.has(record.id) ? 'orders-no-row-border' : ''
              }
              rowKey="id"
              loading={loading}
              columns={leftColumns}
              dataSource={tableRows}
              locale={{ emptyText: loading ? null : <WeeklyForecast /> }}
              tableLayout="fixed"
              pagination={{
                pageSize: 20,
                current: currentPage,
                onChange: (page) => {
                  setCurrentPage(page)
                  scrollToTop()
                },
              }}
              onRow={(record) =>
                record.__divider
                  ? { style: { cursor: 'default', pointerEvents: 'none' } }
                  : {
                      onClick: () => {
                        // 不跳转详情：在对侧（进行中）区域浮出订单详情气泡
                        setPeekOrderId(record.id)
                        setPeekFrom('left')
                      },
                    }
              }
            />
          </div>
          <div style={{ flex: '1 1 0', minWidth: 0 }}>
            <div
              style={{
                fontSize: 15,
                fontWeight: 600,
                textAlign: 'center',
                marginBottom: 10,
                letterSpacing: 1,
              }}
            >
              进行中
            </div>
            <Table
              className="orders-table"
              rowKey="id"
              loading={inProgressLoading}
              columns={rightColumns}
              dataSource={rightRows}
              locale={{ emptyText: inProgressLoading ? null : <WeeklyForecast /> }}
              tableLayout="fixed"
              pagination={{
                pageSize: 20,
                current: inProgressPage,
                onChange: (page) => setInProgressPage(page),
              }}
              onRow={(record) => ({
                onClick: () => {
                  // 不跳转详情：在对侧（预订）区域浮出订单详情气泡
                  setPeekOrderId(record.id)
                  setPeekFrom('right')
                },
              })}
            />
          </div>
          {peekOrderId && peekFrom && (
            <div
              ref={peekRef}
              style={{
                position: 'absolute',
                top: 0,
                ...(peekFrom === 'left' ? { right: 0 } : { left: 0 }),
                width: 'calc(50% - 8px)',
                background: '#f5f5f5',
                border: '1px solid #f0f0f0',
                borderRadius: 8,
                boxShadow:
                  '0 6px 16px 0 rgba(0,0,0,0.08), 0 3px 6px -4px rgba(0,0,0,0.12), 0 9px 28px 8px rgba(0,0,0,0.05)',
                zIndex: 3,
                maxHeight: 'calc(100vh - 200px)',
                // 外层不滚动、裁切，操作栏绝对定位于此，始终浮在底部
                overflow: 'hidden',
                display: 'flex',
                flexDirection: 'column',
              }}
            >
              <div
                style={{
                  flex: 1,
                  minHeight: 0,
                  overflowY: 'auto',
                  padding: `12px 12px ${peekBarHeight}px`,
                }}
              >
                {/* 直接复用订单详情页组件，保证样式与内容一致 */}
                <OrderDetail
                  embedded
                  orderId={peekOrderId}
                  onClose={closePeek}
                  onChanged={() => load()}
                  onActionBarHeightChange={handlePeekBarHeight}
                />
              </div>
            </div>
          )}
        </div>
      ) : (
        <>
      <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }}>
        <Tabs
          className="orders-tabs"
          activeKey={status || 'active'}
          onChange={(key) => {
            // 筛选状态下点击其他 tab：清除筛选，真正切换到该 tab
            if (filtersActive) {
              setFilter(EMPTY_FILTER)
            }
            setStatus(key as OrderStatus | '')
            setCurrentPage(1)
            scrollToTop()
          }}
          items={[
            { key: 'active', label: '预订' },
            { key: 'in_progress', label: '进行中' },
          ]}
          style={{ marginBottom: 0, flex: 1, minWidth: 0 }}
        />
      </div>
      {/* 无订单时保留表头，表格内用未来一周天气预报代替「暂无数据」 */}
      <Table
        className="orders-table"
        // 分隔行与其上一行去掉默认底边线，避免出现多余的两条线
        rowClassName={(record) =>
          noRowBorderIds.has(record.id) ? 'orders-no-row-border' : ''
        }
        rowKey="id"
        loading={loading}
        columns={leftColumns}
        dataSource={tableRows}
        locale={{ emptyText: loading ? null : <WeeklyForecast /> }}
        // 固定布局：列宽不随订单有无、内容长短变化，表头位置始终一致
        tableLayout="fixed"
        components={
          isMobile
            ? {
                header: {
                  cell: ({ style, ...rest }: any) => (
                    <th style={{ ...style, padding: '8px 4px', fontSize: 13, whiteSpace: 'nowrap', textAlign: 'center' }} {...rest} />
                  ),
                },
                body: {
                  cell: ({ style, ...rest }: any) => (
                    <td style={{ ...style, padding: '8px 4px', fontSize: 13, textAlign: 'center' }} {...rest} />
                  ),
                },
              }
            : undefined
        }
        pagination={{
          pageSize: 20,
          current: currentPage,
          onChange: (page) => {
            setCurrentPage(page)
            scrollToTop()
          },
        }}
        onRow={(record) =>
          // 时间分隔行不可点击、不响应悬停高亮
          record.__divider
            ? { style: { cursor: 'default', pointerEvents: 'none' } }
            : {
                onClick: () => {
                  // 进入详情前保存列表快照（数据 + 滚动位置，按当前 URL 参数区分），返回时恢复
                  saveSnapshot()
                  navigate(`/orders/${record.id}`)
                },
              }
        }
      />
        </>
      )}
      <Modal
        title="新建客户"
        open={customerModalOpen}
        onCancel={() => setCustomerModalOpen(false)}
        onOk={submitCustomer}
        destroyOnClose
      >
        <Form form={customerForm} layout="vertical">
          <Form.Item label="姓名">
            <Form.Item name="name" noStyle>
              <Input placeholder="客户姓名" />
            </Form.Item>
          </Form.Item>
          <Form.Item label="手机号">
            <Form.Item name="phone" noStyle>
              <Input placeholder="手机号" type="tel" inputMode="tel" />
            </Form.Item>
          </Form.Item>
          <Form.Item label="性别" name="gender">
            <GenderCheckboxes />
          </Form.Item>
          <Form.Item label="微信昵称" name="wechat_nickname">
            <Input placeholder="微信昵称" />
          </Form.Item>
          <Form.Item label="微信ID" name="wechat_id">
            <Input placeholder="微信ID" />
          </Form.Item>
          <p style={{ color: '#999', marginBottom: 0 }}>
            至少填写姓名或微信昵称中的一项即可保存；手机号、微信ID可选填。
          </p>
        </Form>
      </Modal>
    </Card>
  )
}
