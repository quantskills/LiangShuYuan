export type ResearchValueKind = 'source' | 'calculation' | 'inference'
export type ResearchChartType = 'line' | 'bar' | 'area' | 'scatter' | 'candlestick'

export interface ResearchProvenance {
  provider: string
  method?: string | undefined
  retrievedAt: string
  asOf?: string | undefined
  parameters?: unknown
  resultRef?: string | undefined
  warnings?: string[] | undefined
}
export interface ResearchDataset {
  id: string; name: string; columns: string[]; rows: Array<Record<string, unknown>>
  kind: ResearchValueKind; provenance: ResearchProvenance; createdAt: string
}
export interface ResearchChart {
  id: string; title: string; type: ResearchChartType; datasetId: string
  xColumn: string; yColumns: string[]; createdAt: string
}
export interface ResearchNotebook {
  id: string; title: string; notes: string; notesKind: 'inference'; datasets: ResearchDataset[]
  charts: ResearchChart[]; createdAt: string; updatedAt: string
}
export interface ResearchNotebookSummary { id: string; title: string; datasetCount: number; chartCount: number; rowCount: number; createdAt: string; updatedAt: string }
export interface ResearchExport { filename: string; mimeType: string; base64: string }
