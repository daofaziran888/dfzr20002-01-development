/** 换位预留专用类型：可换入展位视图、测绘口径与预留裁决。 */

export interface SurveyRow {
  id: number
  status: string
  测绘编号: string
  场馆名称: string
  展期: string
  版本: string
  测绘可用面积: number
  签字齐全: boolean
  签署时间: string
  /** 仅候选视图返回 */
  is_effective?: boolean
  口径说明?: string
}

export interface OccupancyItem {
  展位编号: string
  面积: number
  status: string
}

export interface ReservationRow {
  id: number
  status: string
  受理编号: string
  场馆名称: string
  展期: string
  申请人: string
  原展位: string
  换入面积: number
  关联测绘: string
  确认测绘: string
  保留展位: string
  client_request_id: string
  申请时间: string
  确认时间: string
  放弃时间: string
  受理结论?: string
  备注说明?: string
  [key: string]: unknown
}

export interface CapacitySnapshot {
  场馆名称: string
  展期: string
  effective_survey: SurveyRow | null
  survey_area: number | null
  existing_occupancy: { total: number; booths: OccupancyItem[] }
  measured_remaining: number | null
  confirmed_reservations: ReservationRow[]
  confirmed_area: number
  pending_reservations: ReservationRow[]
  pending_area: number
  abandoned_count: number
  available_for_swap: number | null
  venue_total_remaining: number | null
  has_effective_survey: boolean
}

export interface ReservationEvaluation {
  reservation: ReservationRow
  受理编号: string
  status: string
  can_confirm: boolean
  decision_reason: string
  effective_survey: SurveyRow | null
  linked_survey: (SurveyRow & { is_effective?: boolean }) | null
  linked_survey_effective: boolean
  available_for_this: number | null
  shortfall: number
  retained_booth: { 展位编号: string; 面积: number; 所属区域: string; status: string } | null
  retained_booth_note: string
  measured_remaining: number | null
  confirmed_area: number
}

export interface SwapBoard {
  items: ReservationEvaluation[]
  total: number
  confirmable_count: number
  pending_count: number
  capacities: CapacitySnapshot[]
  generated_at: string
}

export interface AvailabilityView {
  items: CapacitySnapshot[]
  total: number
  generated_at: string
}

export interface ReservationSheet {
  ok: boolean
  reservation: ReservationRow
  evaluation: ReservationEvaluation
  capacity: CapacitySnapshot
  retained_booth: ReservationEvaluation['retained_booth']
  confirmable: boolean
}

export interface SwapActionResult {
  ok: boolean
  message?: string
  reason?: string
  entry?: ReservationRow | null
  reused?: boolean
  evaluation?: ReservationEvaluation
  released_area?: number
  capacity?: CapacitySnapshot
  retained_booth?: ReservationEvaluation['retained_booth']
  rolled_back?: ReservationRow[]
}

export interface SurveyCompare {
  场馆名称: string
  展期: string
  items: SurveyRow[]
  capacity: CapacitySnapshot
}
