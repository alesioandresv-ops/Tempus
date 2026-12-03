import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { api } from '@/services/api'
import { etiqueta, palabra, usePerfilVertical } from '@/lib/verticales'
import type { ClienteDePanel, ReservaDePanel } from '@/types'
import {
  ETIQUETAS_ESTADO,
  formatearFechaHora,
  formatearPrecio,
  formatearTelefono,
  mensajeDeError,
  MensajeDeError,
} from './comun'

const LIMITE = 50

/**
 * Pestaña Clientes del admin (Fase D).
 *
 * Lista real de `/business/clientes` con la búsqueda por nombre o teléfono, los
 * totales agregados sobre `bookings` (reservas, gasto de confirmadas/completadas,
 * última visita, profesional más frecuente) y, al hacer click en una fila, el
 * historial completo del cliente desde `/business/clientes/{id}/reservas`:
 * fecha, profesional, servicio, precio y estado.
 *
 * `busquedaInicial` es el término que llega desde el buscador del header (el
 * `?q=` de la URL). Se siembra el estado local al montar; el padre remonta el
 * componente con una `key` cuando cambia, así una búsqueda nueva no queda pisada
 * por el estado de la anterior.
 */
export function ClientesTab({ busquedaInicial = '' }: { busquedaInicial?: string }) {
  const g = usePerfilVertical()?.glosario
  const [busqueda, setBusqueda] = useState(busquedaInicial)
  const [busquedaAplicada, setBusquedaAplicada] = useState(busquedaInicial.trim())
  const [detalle, setDetalle] = useState<ClienteDePanel | null>(null)

  const { data: clientes, isLoading, isError, error } = useQuery({
    queryKey: ['clientes', busquedaAplicada],
    queryFn: () =>
      api.listarClientes({
        busqueda: busquedaAplicada || undefined,
        limite: LIMITE,
      }),
  })

  const aplicar = () => {
    setBusquedaAplicada(busqueda.trim())
    setDetalle(null)
  }

  const limpiar = () => {
    setBusqueda('')
    setBusquedaAplicada('')
    setDetalle(null)
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{etiqueta(g, 'clientes', 'Clientes')}</CardTitle>
          <CardDescription>
            El historial se arma a partir del registro de{' '}
            {palabra(g, 'reservas', 'reservas')}: cuántas veces vino, cuánto
            gastó en {palabra(g, 'reservas', 'reservas')} con estado confirmado
            o completado y con quién se atiende más. Click en una fila para ver
            el detalle completo.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1">
              <span className="text-sm font-medium">Búsqueda</span>
              <Input
                placeholder={`Nombre o teléfono del ${palabra(g, 'cliente', 'cliente')}`}
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && aplicar()}
              />
            </label>
          </div>
          <div className="flex items-center gap-2">
            <Button onClick={aplicar}>Buscar</Button>
            <Button variant="outline" onClick={limpiar}>
              Limpiar
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Historial</CardTitle>
          <CardDescription>
            {clientes && clientes.length === 0
              ? `Sin ${palabra(g, 'clientes', 'clientes')} para la búsqueda elegida.`
              : `${clientes?.length ?? 0} ${palabra(g, 'clientes', 'clientes')}${busquedaAplicada ? ` que matchean "${busquedaAplicada}"` : ''}`}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <p className="text-sm text-muted-foreground">
              Cargando {palabra(g, 'clientes', 'clientes')}...
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{etiqueta(g, 'cliente', 'Cliente')}</TableHead>
                  <TableHead>{etiqueta(g, 'reservas', 'Reservas')}</TableHead>
                  <TableHead>Total gastado</TableHead>
                  <TableHead>Última visita</TableHead>
                  <TableHead>
                    {etiqueta(g, 'profesional', 'Profesional')} frecuente
                  </TableHead>
                  <TableHead className="text-right">Acciones</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(clientes ?? []).map((c) => (
                  <TableRow key={c.id}>
                    <TableCell>
                      <div className="font-medium">
                        {c.first_name} {c.last_name ?? ''}
                      </div>
                      {formatearTelefono(c.phone_e164) && (
                        <div className="text-xs text-muted-foreground">
                          {formatearTelefono(c.phone_e164)}
                        </div>
                      )}
                    </TableCell>
                    <TableCell>{c.total_reservas}</TableCell>
                    <TableCell className="whitespace-nowrap">
                      {formatearPrecio(c.total_gastado)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {c.ultima_reserva ? formatearFechaHora(c.ultima_reserva) : '—'}
                    </TableCell>
                    <TableCell>{c.profesional_mas_frecuente ?? '—'}</TableCell>
                    <TableCell className="text-right">
                      <Button variant="outline" size="sm" onClick={() => setDetalle(c)}>
                        Ver historial
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          {isError && <MensajeDeError error={mensajeDeError(error)} />}
        </CardContent>
      </Card>

      {detalle && (
        <HistorialModal cliente={detalle} onCerrar={() => setDetalle(null)} />
      )}
    </div>
  )
}

/**
 * Modal con el historial completo del cliente.
 *
 * Reutiliza la misma fila del listado de reservas (`ReservaDePanel`), que ya
 * trae servicio, profesional, precio y estado desnormalizados.
 */
function HistorialModal({
  cliente,
  onCerrar,
}: {
  cliente: ClienteDePanel
  onCerrar: () => void
}) {
  const g = usePerfilVertical()?.glosario
  const { data: pagina, isLoading, isError, error } = useQuery({
    queryKey: ['historial-cliente', cliente.id],
    queryFn: () => api.historialCliente(cliente.id, { limite: LIMITE }),
  })

  const reservas = pagina?.items ?? []

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onCerrar}
    >
      <div
        className="max-h-[85vh] w-full max-w-2xl space-y-4 overflow-y-auto rounded-lg border bg-background p-6 shadow-lg"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold">
              {cliente.first_name} {cliente.last_name ?? ''}
            </h2>
            <p className="text-sm text-muted-foreground">
              {formatearTelefono(cliente.phone_e164) || 'Sin teléfono'} ·{' '}
              {cliente.total_reservas} {palabra(g, 'reservas', 'reservas')} ·{' '}
              {formatearPrecio(cliente.total_gastado)} gastados
            </p>
            <p className="text-sm text-muted-foreground">
              Última visita:{' '}
              {cliente.ultima_reserva
                ? formatearFechaHora(cliente.ultima_reserva)
                : '—'}
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={onCerrar}>
            Cerrar
          </Button>
        </div>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Cargando historial...</p>
        ) : reservas.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Sin {palabra(g, 'reservas', 'reservas')} en el historial.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Fecha</TableHead>
                <TableHead>{etiqueta(g, 'profesional', 'Profesional')}</TableHead>
                <TableHead>{etiqueta(g, 'servicio', 'Servicio')}</TableHead>
                <TableHead>Precio</TableHead>
                <TableHead>Estado</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {reservas.map((r: ReservaDePanel) => (
                <TableRow key={r.id}>
                  <TableCell className="whitespace-nowrap">
                    {formatearFechaHora(r.starts_at)}
                  </TableCell>
                  <TableCell>{r.profesional_nombre ?? '—'}</TableCell>
                  <TableCell>{r.servicio_nombre ?? '—'}</TableCell>
                  <TableCell className="whitespace-nowrap">
                    {formatearPrecio(r.price_snapshot)}
                  </TableCell>
                  <TableCell>{ETIQUETAS_ESTADO[r.status] ?? r.status}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {isError && <MensajeDeError error={mensajeDeError(error)} />}
      </div>
    </div>
  )
}