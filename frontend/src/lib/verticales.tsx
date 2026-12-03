import { createContext, useContext, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { GlosarioVertical, Vertical, VerticalProfile } from '@/types'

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

/**
 * Una palabra del glosario, o `porDefecto` mientras el catálogo carga.
 *
 * El catálogo llega por su propio GET, así que el primer render del panel puede
 * no tenerlo todavía. Devolver el texto viejo un instante es mejor que bloquear
 * la pantalla o duplicar el glosario acá; cuando llega, React vuelve a pintar.
 */
export function palabra(
  glosario: GlosarioVertical | undefined,
  campo: keyof GlosarioVertical,
  porDefecto: string,
): string {
  return glosario?.[campo] ?? porDefecto
}

/** Igual que `palabra`, con la inicial en mayúscula (para títulos y botones). */
export function etiqueta(
  glosario: GlosarioVertical | undefined,
  campo: keyof GlosarioVertical,
  porDefecto: string,
): string {
  const texto = palabra(glosario, campo, porDefecto)
  return texto.charAt(0).toUpperCase() + texto.slice(1)
}

const ContextoPerfil = createContext<VerticalProfile | null>(null)

/**
 * Hace visible el perfil del rubro a todo el panel sin pasar props por cada
 * pestaña. `vertical` sale de `GET /business/me` (que no exige scopes) y el
 * glosario del catálogo público, cacheado una hora.
 */
export function PerfilVerticalProvider({
  vertical,
  children,
}: {
  vertical: Vertical | string | null | undefined
  children: ReactNode
}) {
  const { data } = useVerticales()
  return (
    <ContextoPerfil.Provider value={perfilDe(vertical, data)}>
      {children}
    </ContextoPerfil.Provider>
  )
}

/**
 * Perfil del rubro del negocio logueado, o `null` mientras carga.
 *
 * Devolver `null` es deliberado: quien lo consuma usa `palabra`/`etiqueta`, que
 * ya traen el texto por defecto para ese primer render.
 */
export function usePerfilVertical(): VerticalProfile | null {
  return useContext(ContextoPerfil)
}
