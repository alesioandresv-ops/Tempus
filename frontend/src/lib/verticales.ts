import { useQuery } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { Vertical, VerticalProfile } from '@/types'

/**
 * Catálogo de rubros, cacheado por React Query.
 *
 * **No hay etiquetas hardcodeadas en las pantallas.** El backend es el único que
 * decide cómo se llama el cliente de una barbería ("cliente") y el de un
 * consultorio ("paciente"). Si mañana se agrega un rubro, se toca
 * `backend/app/modules/businesses/verticales.py` y esta pantalla lo muestra sin
 * cambiar una línea de React.
 */
const CLAVE = ['verticales'] as const

export function useVerticales() {
  return useQuery({
    queryKey: CLAVE,
    queryFn: api.obtenerVerticales,
    // Los presets cambian con un deploy, no con el uso: una hora de caché evita
    // pedirlos en cada navegación sin volverlos eternos.
    staleTime: 60 * 60 * 1000,
  })
}

/** El perfil de un rubro, con `estetica` como fallback si todavía no cargó. */
export function perfilDe(
  vertical: Vertical | string | null | undefined,
  perfiles: VerticalProfile[] | undefined,
): VerticalProfile | null {
  if (!perfiles?.length) return null
  return perfiles.find((perfil) => perfil.clave === (vertical ?? 'estetica')) ?? perfiles[0]
}

/** El nombre corto del rubro para un selector. */
export function nombreDe(
  vertical: Vertical | string | null | undefined,
  perfiles: VerticalProfile[] | undefined,
): string {
  return perfilDe(vertical, perfiles)?.nombre ?? 'Estética y barbería'
}
