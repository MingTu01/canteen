/**
 * 订餐提交(并发版)
 *
 * 抽自 OrderConfirm.vue 的 submit()。原实现是双重 for-of 串行 await:
 *
 *   for (const dg of dateGroups) {
 *     for (const mg of dg.meals) {
 *       await api.post('/order', {...})     // 订一周 = 7 天 × 3 餐 = 21 次串行往返
 *     }
 *   }
 *
 * 按 150ms/次往返估算,订一周是 3.15 秒纯网络等待,低配终端上更久 ——
 * 这正是用户感受到的「点了确认之后一直转圈」。改为一次性并发发出后,
 * 总耗时 ≈ 单次往返。
 *
 * 用 allSettled 而非 all:
 *   各餐别是彼此独立的下单动作,某一餐失败(已过截止、余额不足、菜品下架)
 *   不该让其他餐回滚。用 allSettled 收全量结果,再按业务语义归类。
 */
import api from '@/api'
import type { CartDateGroup, Employee } from '@/store/order'

export interface SubmitFailure {
  /** `${date}|${mealType}` */
  key: string
  message: string
}

export interface SubmitOutcome {
  /** 下单成功的餐次 */
  successKeys: string[]
  /** 后端判定"该餐已下单/已订餐"的餐次:视为已订,前端清理购物车但不报错 */
  alreadyOrderedKeys: string[]
  /** 真正失败的餐次(保留在购物车供重试) */
  failures: SubmitFailure[]
}

export async function submitOrders(
  emp: Employee,
  groups: CartDateGroup[],
): Promise<SubmitOutcome> {
  /** 摊平为待提交任务列表:一个「日期 + 餐别」一个请求 */
  const tasks: {
    key: string
    date: string
    mealType: number
    items: { dishId: number; quantity: number }[]
  }[] = []

  for (const dg of groups) {
    for (const mg of dg.meals) {
      tasks.push({
        key: `${dg.date}|${mg.mealType}`,
        date: dg.date,
        mealType: mg.mealType,
        items: mg.items.map((i) => ({ dishId: i.dishId, quantity: i.quantity })),
      })
    }
  }

  const settled = await Promise.allSettled(
    tasks.map((t) =>
      api.post('/order', {
        storeId: emp.storeId,
        employeeId: emp.id,
        date: t.date,
        mealType: t.mealType,
        items: t.items,
      }),
    ),
  )

  const outcome: SubmitOutcome = {
    successKeys: [],
    alreadyOrderedKeys: [],
    failures: [],
  }

  settled.forEach((r, i) => {
    const key = tasks[i].key
    if (r.status === 'fulfilled') {
      outcome.successKeys.push(key)
      return
    }
    const msg =
      (r.reason as { response?: { data?: { message?: string } } })?.response?.data?.message ||
      '下单失败'
    if (msg.includes('已下单') || msg.includes('已订餐')) {
      outcome.alreadyOrderedKeys.push(key)
    } else {
      outcome.failures.push({ key, message: msg })
    }
  })

  return outcome
}
