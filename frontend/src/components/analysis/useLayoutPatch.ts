import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, type Detail, type Layout } from '../../lib/api'
import { useToast } from '../ui'

/** PATCH a layout and merge the server's answer into the cached analysis (no flicker). */
export function useLayoutPatch(analysisId: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<Layout> }) => api.patchLayout(id, patch),
    onSuccess: (layout) => {
      qc.setQueryData<Detail>(['analysis', analysisId], (d) => (d ? { ...d, layouts: d.layouts.map((l) => (l.id === layout.id ? layout : l)) } : d))
    },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
}
