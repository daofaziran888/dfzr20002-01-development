/** 换位预留 API：可换入展位视图、测绘口径、预留受理/确认/放弃。 */
import { request } from './client'
import type {
  AvailabilityView,
  ReservationSheet,
  SurveyCompare,
  SwapActionResult,
  SwapBoard,
} from '@/data/swap-types'

const SWAP_BASE = '/api/swap'

async function parse<T>(response: Response): Promise<T> {
  const payload = await response.json()
  if (!response.ok) {
    const detail = (payload as { detail?: string }).detail
    throw new Error(detail || `接口返回 ${response.status}`)
  }
  return payload as T
}

function query(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value)
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export async function fetchAvailability(venue?: string, period?: string): Promise<AvailabilityView> {
  const response = await request(`${SWAP_BASE}/availability${query({ venue, period })}`)
  return parse<AvailabilityView>(response)
}

export async function fetchSwapBoard(venue?: string, period?: string): Promise<SwapBoard> {
  const response = await request(`${SWAP_BASE}/reservations${query({ venue, period })}`)
  return parse<SwapBoard>(response)
}

export async function fetchReservationSheet(id: number): Promise<ReservationSheet> {
  const response = await request(`${SWAP_BASE}/reservations/${id}`)
  return parse<ReservationSheet>(response)
}

export async function fetchSurveyCompare(venue: string, period: string): Promise<SurveyCompare> {
  const response = await request(`${SWAP_BASE}/surveys/compare${query({ venue, period })}`)
  return parse<SurveyCompare>(response)
}

export async function issueReservation(values: Record<string, unknown>): Promise<SwapActionResult> {
  const response = await request(`${SWAP_BASE}/reservations`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return parse<SwapActionResult>(response)
}

export async function confirmReservation(id: number): Promise<SwapActionResult> {
  const response = await request(`${SWAP_BASE}/reservations/${id}/confirm`, { method: 'POST' })
  return parse<SwapActionResult>(response)
}

export async function abandonReservation(id: number): Promise<SwapActionResult> {
  const response = await request(`${SWAP_BASE}/reservations/${id}/abandon`, { method: 'POST' })
  return parse<SwapActionResult>(response)
}

export async function activateSurvey(id: number): Promise<SwapActionResult & { survey?: unknown }> {
  const response = await request(`${SWAP_BASE}/surveys/${id}/activate`, { method: 'POST' })
  return parse<SwapActionResult & { survey?: unknown }>(response)
}
