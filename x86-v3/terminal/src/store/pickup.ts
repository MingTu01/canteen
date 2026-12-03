import { reactive } from 'vue'

/** 取餐流程中识别到的员工 */
export interface PickupEmployee {
  id: number
  name: string
  departmentName: string
  cardNo: string
  balance: number
  storeId: number
  /** 头像 URL（可选） */
  avatar?: string
}

/** 取餐流程中待取餐的订单 */
export interface PickupOrder {
  id: number
  mealType: number
  date: string
  totalAmount: number
  /** 订单来源: 0-正常订餐, 1-未订餐用餐 */
  orderSource?: number
  orderItems: {
    dishName: string
    price: number
    quantity: number
    dishImage?: string
    /** 辣度: 0-不辣, 1-微辣, 2-中辣, 3-特辣 */
    spiceLevel?: number
  }[]
}

/* ============================================================================
 * ★ 开发态布局注入（生产构建会被完全摇掉，别删也别依赖它）
 *
 * 用途：URL 带 `?__pickupMock=N`（N = 菜品数）时，把取餐信息页直接渲染成
 * N 个菜的场景，用于**本地截图与布局几何实测** —— 不用刷卡、不用核销、
 * 不连任何真实服务器。
 *
 * 为什么写在 store 里而不是 main.ts：store 模块是整个应用**最早同步执行**的
 * 业务模块，在这里赋值才能保证「首帧就读得到」。用动态 import 会在
 * `app.mount()` 之后才完成，此时 `PickupInfo` 的 onMounted 已经因为
 * `employee == null` 跳回待机页了（时序坑，已踩）。
 *
 * 为什么这样安全：
 * - `import.meta.env.DEV` 在 `vite build` 时是常量 false ⇒ 下面整段为死代码，
 *   会被 rollup 消除。**上线前仍必须 grep 产物确认 `__pickupMock` 不存在。**
 * - 只写内存与 localStorage，**不触碰任何后端数据**；
 * - `serverUrl` 指向**不可达端口 15999** ⇒ branding / meal-slots 等接口必然失败，
 *   请求不会打到真实服务器（页面靠 `mealTypeTime` 的默认时段兜底照常渲染），
 *   同时绕开了 vite dev server 的 `/api → localhost:8080` 代理。
 * ========================================================================== */

/** 开发态演示菜单（真实中餐菜名） */
const MOCK_MENU = [
  { dishName: '宫保鸡丁', price: 12, quantity: 1, spiceLevel: 2 },
  { dishName: '番茄炒蛋', price: 8, quantity: 1, spiceLevel: 0 },
  { dishName: '麻婆豆腐', price: 6, quantity: 2, spiceLevel: 3 },
  { dishName: '清炒时蔬', price: 5, quantity: 1, spiceLevel: 0 },
  { dishName: '酸辣土豆丝', price: 7, quantity: 1, spiceLevel: 2 },
  { dishName: '红烧肉', price: 15, quantity: 1, spiceLevel: 0 },
]

/** 解析 `__pickupMock=N`（hash 路由下参数在 location.hash 的 `?` 之后） */
function readMockCount(): number {
  const at = location.hash.indexOf('?')
  const params = new URLSearchParams(at >= 0 ? location.hash.slice(at + 1) : location.search)
  const raw = params.get('__pickupMock')
  if (!raw) return 0
  const n = Number(raw)
  return Number.isFinite(n) ? Math.max(1, Math.min(8, Math.trunc(n))) : 0
}

interface PickupState {
  employee: PickupEmployee | null
  order: PickupOrder | null
}

/** 开发态初值；生产构建下整个函数被折叠成「返回空」并进一步消除 */
function devMockState(): PickupState {
  const empty: PickupState = { employee: null, order: null }
  if (!import.meta.env.DEV) return empty

  const count = readMockCount()
  if (!count) return empty

  try {
    localStorage.setItem(
      'terminal_config_v2',
      JSON.stringify({
        serverUrl: 'http://127.0.0.1:15999', // 不可达 ⇒ 绝不触达真实服务器
        token: 'pickup-mock-token',
        storeId: 900001,
        storeName: '演示食堂(数据注入)',
        deviceLabel: '布局截图用',
        mode: 'pickup',
        boundAt: new Date().toISOString(),
      }),
    )
  } catch {
    return empty
  }

  const items = MOCK_MENU.slice(0, count).map((d) => ({ ...d, dishImage: '' }))
  console.info(`[pickupMock] 已注入 ${count} 个菜（serverUrl 指向死端口，不会触达真实服务器）`)
  return {
    employee: {
      id: 900001,
      name: '张伟',
      departmentName: '研发中心',
      cardNo: '900001',
      balance: 0,
      storeId: 900001,
    },
    order: {
      id: 900001,
      mealType: 2, // 午餐
      date: new Date().toISOString().slice(0, 10),
      totalAmount: items.reduce((s, it) => s + it.price * it.quantity, 0),
      orderSource: 0,
      orderItems: items,
    },
  }
}

const initial = devMockState()

export const pickupStore = reactive({
  employee: initial.employee as PickupEmployee | null,
  order: initial.order as PickupOrder | null,
})

export function resetPickupFlow() {
  pickupStore.employee = null
  pickupStore.order = null
}
