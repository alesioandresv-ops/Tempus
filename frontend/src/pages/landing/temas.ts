/**
 * La piel de la landing de captacion de clientes.
 *
 * **Queda un solo estilo: aurora.** Antes habia tres direcciones visuales
 * (`aurora`, `calido`, `minimal`) para elegir con `?tema=`. Se eligio aurora, asi
 * que los otros dos temas y el selector se borraron. El tipo y el mapa se dejan
 * con forma de coleccion--no como constantes sueltas--para que reponer un tema
 * sea agregar una entrada aca, sin tocar `LandingPage.tsx`.
 *
 * Cada valor es una lista de clases Tailwind escrita literal (nada armado con
 * concatenacion) para que el detector de utilidades de Tailwind las vea.
 *
 * Ningun tema toca `font-sans`: son utilidades opt-in (`font-inter`, `font-display`,
 * `font-serif-brand`) para no reestilizar el panel ya aprobado.
 */

export type ClaveTema = "aurora";

export interface Tema {
  clave: ClaveTema;
  nombre: string;
  /** Frase corta que describe el estilo. */
  lema: string;

  // Superficies
  pagina: string;
  navFondo: string;
  pieFondo: string;
  bandaSuave: string;

  // Texto
  textoFuerte: string;
  textoSuave: string;
  borde: string;
  divisor: string;

  // Tarjetas
  tarjeta: string;
  tarjetaDestacada: string;

  // Acento
  acentoPill: string;
  acentoBg: string;
  acentoTexto: string;
  /** Acento legible sobre la tarjeta de precio destacada (siempre oscura). */
  acentoDestacado: string;
  gradienteTexto: string;

  // Botones
  botonPrimario: string;
  botonSecundario: string;

  // Tipografia y decoracion
  fuenteTitulo: string;
  blobs: string[];
  mockFondo: string;
  mockAcento: string;
}

export const TEMAS: Record<ClaveTema, Tema> = {
  /**
   * Aurora: tinta profunda con brillos de teal e indigo y superficies de vidrio.
   * El registro "SaaS premium" (Linear, Vercel) pero con un acento mas sobrio:
   * teal como color principal e indigo como secundario, en lugar del violeta/
   * fuchsia que leia como "barberia de noche". El fondo subio de #070B1A a
   * #0B1220 para que el panel oscuro no se vea casi negro puro.
   */
  aurora: {
    clave: "aurora",
    nombre: "Aurora",
    lema: "Oscuro, con brillo de teal y vidrio",

    pagina: "bg-[#0B1220] text-slate-100",
    navFondo: "border-b border-white/10 bg-[#0B1220]/80 backdrop-blur-xl",
    pieFondo: "border-t border-white/10 bg-[#080F1A]",
    bandaSuave: "bg-white/[0.02]",

    textoFuerte: "text-white",
    textoSuave: "text-slate-400",
    borde: "border-white/10",
    divisor: "border-white/10",

    tarjeta:
      "rounded-2xl border border-white/10 bg-white/[0.03] backdrop-blur-sm transition-colors hover:border-white/20",
    tarjetaDestacada:
      "rounded-2xl border border-teal-400/40 bg-gradient-to-b from-teal-500/[0.14] to-white/[0.02] shadow-[0_0_60px_-15px_rgba(20,184,166,0.45)]",

    acentoPill:
      "inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs font-medium text-teal-200",
    acentoBg: "bg-teal-500/15 text-teal-200 ring-1 ring-inset ring-teal-400/30",
    acentoTexto: "text-teal-300",
    acentoDestacado: "text-teal-300",
    gradienteTexto:
      "bg-gradient-to-r from-teal-300 via-emerald-300 to-indigo-300 bg-clip-text text-transparent bg-[length:200%_auto] animate-brillo",

    botonPrimario: "bg-white text-slate-900 hover:bg-slate-200",
    botonSecundario: "border border-white/15 bg-white/5 text-white hover:bg-white/10",

    fuenteTitulo: "font-display",
    blobs: [
      "absolute -top-40 -left-32 h-[520px] w-[520px] rounded-full bg-teal-600/20 blur-[120px] animate-flotar-lento",
      "absolute -top-16 right-0 h-[460px] w-[460px] rounded-full bg-indigo-500/15 blur-[130px] animate-flotar-lento",
      "absolute top-64 left-1/3 h-[420px] w-[420px] rounded-full bg-emerald-600/10 blur-[140px]",
    ],
    mockFondo: "border-white/10 bg-[#0C1524]/90 backdrop-blur-xl",
    mockAcento: "bg-teal-500/20 text-teal-200",
  },
};

export const CLAVES_TEMAS = Object.keys(TEMAS) as ClaveTema[];
