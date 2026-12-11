import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ArrowRight, BarChart3, FileSpreadsheet, KeyRound, Layers, ShieldCheck, SlidersHorizontal, Smartphone } from 'lucide-react'
import { InstallButton, Logo, ProgressBar, Reveal, ThemeToggle } from '../components/ui'

const STAGES = ['Layouts', 'Survey numbers', 'Search plan', 'EC search', 'Parse ECs', 'Enrich', 'Analyse', 'Workbook']
const UNITS = [2, 5, 9, 7, 12, 10, 14, 11]
const PRICE = [0.18, 0.26, 0.31, 0.42, 0.5, 0.58, 0.7, 0.78]

function DemoCard() {
  const [i, setI] = useState(3)
  const [p, setP] = useState(0.2)
  useEffect(() => {
    const t = window.setInterval(() => {
      setP((x) => {
        if (x >= 1) { setI((s) => (s + 1) % STAGES.length); return 0.05 }
        return Math.min(1, x + 0.09)
      })
    }, 380)
    return () => window.clearInterval(t)
  }, [])
  const W = 440, H = 170
  const pts = PRICE.map((v, k) => [20 + (k * (W - 40)) / (PRICE.length - 1), H - 20 - v * (H - 50)] as const)
  const path = pts.map(([x, y], k) => `${k ? 'L' : 'M'}${x},${y}`).join(' ')
  return (
    <div className="card animate-float overflow-hidden">
      <div className="flex items-center gap-2 border-b border-line/70 px-5 py-3">
        <span className="h-2.5 w-2.5 rounded-full bg-brand/40" /><span className="h-2.5 w-2.5 rounded-full bg-brand/40" /><span className="h-2.5 w-2.5 rounded-full bg-brand/40" />
        <span className="label ml-2">Live demo · sample data</span>
      </div>
      <div className="grid gap-5 p-5 sm:p-6">
        <div>
          <div className="mb-2 flex items-center justify-between">
            <span className="label">Stage {i + 1} of 8</span>
            <span className="font-mono text-xs text-brand">{STAGES[i]} · {Math.round(p * 100)}%</span>
          </div>
          <ProgressBar value={(i + p) / STAGES.length} running height={12} />
          <div className="mt-3 grid grid-cols-8 gap-1.5">
            {STAGES.map((s, k) => (
              <motion.span key={s} title={s} animate={{ backgroundColor: k < i ? 'rgb(47 91 255)' : k === i ? 'rgb(255 209 102)' : 'rgb(var(--line))' }} className="h-1.5 rounded-full" />
            ))}
          </div>
        </div>
        <div className="rounded-2xl border border-line/70 bg-card/60 p-3">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Sample chart: plots sold per quarter and price trend">
            {UNITS.map((u, k) => {
              const bw = 26, x = 20 + (k * (W - 40)) / (UNITS.length - 1) - bw / 2, h = (u / 14) * (H - 50)
              return <motion.rect key={k} x={x} width={bw} rx={7} fill="rgb(var(--brand))" opacity={0.85} initial={{ y: H - 20, height: 0 }} animate={{ y: H - 20 - h, height: h }} transition={{ delay: 0.15 * k, duration: 0.8, ease: [0.22, 1, 0.36, 1] }} />
            })}
            <motion.path d={path} fill="none" stroke="rgb(217 119 6)" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" {...({ initial: { pathLength: 0 }, animate: { pathLength: 1 } } as object)} transition={{ duration: 1.8, delay: 0.5, ease: 'easeInOut' }} />
            {pts.map(([x, y], k) => <motion.circle key={k} cx={x} cy={y} r={4} fill="rgb(217 119 6)" initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ delay: 0.6 + k * 0.18 }} />)}
          </svg>
          <div className="flex justify-between px-1 font-mono text-[10px] text-muted"><span>Q1</span><span>plots sold per quarter</span><span>₹ / sqft trend</span><span>Q8</span></div>
        </div>
        <div className="flex items-center gap-3 rounded-2xl border border-warn/30 bg-warn/10 px-4 py-3">
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-warn/20 text-warn"><KeyRound size={17} /></span>
          <div className="min-w-0 flex-1"><p className="text-sm font-semibold">2 CAPTCHAs waiting</p><p className="truncate text-xs text-muted">Type them once, everything else is automatic</p></div>
          <span className="animate-pulse font-mono text-xs text-warn">●</span>
        </div>
      </div>
    </div>
  )
}

const STEPS = [
  ['Describe', 'Name your subject land and the neighbouring layouts, or let TNRERA and Gemini suggest them within a radius.'],
  ['Plan', 'PlotWise finds survey numbers, villages and registration offices. You review and edit the search plan.'],
  ['Search', 'Each EC search runs automatically. When a CAPTCHA appears it joins one queue for you to type.'],
  ['Analyse', 'ECs are parsed, sales are classified, and quarterly absorption and prices land in your Excel.'],
]
const FEATURES = [
  { icon: KeyRound, t: 'One CAPTCHA queue', d: 'Every CAPTCHA, from every search, waits in one place. Type, press Enter, next.' },
  { icon: BarChart3, t: 'Live progress', d: 'A loading bar and an eight-stage tracker show exactly what is happening and where.' },
  { icon: SlidersHorizontal, t: 'Everything configurable', d: 'Date ranges, sale rules, price basis, quarters, fonts, workbook title. All in Settings.' },
  { icon: FileSpreadsheet, t: 'Your Excel format', d: 'Details, absorption and price-trend blocks exactly like the client sample, plus audit sheets.' },
  { icon: ShieldCheck, t: 'Traceable numbers', d: 'Each value shows where it came from: TNRERA, Gemini, EC, or you. Your edits always win.' },
  { icon: Smartphone, t: 'Installable app', d: 'A PWA for phone and laptop. Install it, get a notification when a CAPTCHA needs you.' },
]

export default function Landing() {
  return (
    <div className="min-h-screen overflow-x-hidden">
      <header className="sticky top-0 z-50 border-b border-line/50 bg-base/60 backdrop-blur-xl">
        <div className="mx-auto flex h-[72px] max-w-7xl items-center gap-6 px-4 sm:px-8">
          <Logo />
          <nav className="mx-auto hidden gap-8 font-mono text-[11px] uppercase tracking-[0.25em] text-muted md:flex">
            {[['how', 'How it works'], ['features', 'Features'], ['output', 'Output']].map(([id, l]) => (
              <a key={id} href={`#${id}`} className="transition hover:text-brand">{l}</a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2 md:ml-0">
            <InstallButton className="hidden sm:inline-flex" />
            <ThemeToggle />
            <Link to="/app" className="btn btn-primary">Open the app <ArrowRight size={14} /></Link>
          </div>
        </div>
      </header>

      <section className="mx-auto grid max-w-7xl items-center gap-12 px-4 pb-20 pt-14 sm:px-8 lg:grid-cols-[1.05fr_1fr] lg:pt-20">
        <div>
          <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="label mb-6">Tamil Nadu land market analysis</motion.p>
          <h1 className="display text-[clamp(3.6rem,10vw,8.2rem)] leading-[0.88]">
            <motion.span className="block italic text-brand" initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, ease: [0.22, 1, 0.36, 1] }}>Know</motion.span>
            <motion.span className="block" initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}>the pace of</motion.span>
            <motion.span className="block text-brand/90" initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, delay: 0.2, ease: [0.22, 1, 0.36, 1] }}>every plot.</motion.span>
          </h1>
          <motion.p className="mt-8 max-w-xl text-lg leading-relaxed text-muted" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5 }}>
            Give PlotWise a subject land and its neighbouring layouts. It pulls their Encumbrance Certificates and shows plots sold per quarter and the prices they fetched, ready as an Excel workbook.
          </motion.p>
          <motion.div className="mt-9 flex flex-wrap gap-3" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.65 }}>
            <Link to="/app/new" className="btn btn-primary !px-7 !py-4">Start an analysis <ArrowRight size={15} /></Link>
            <a href="#how" className="btn btn-ghost !px-7 !py-4">See how it works</a>
          </motion.div>
        </div>
        <motion.div initial={{ opacity: 0, y: 40, rotate: 1 }} animate={{ opacity: 1, y: 0, rotate: 0 }} transition={{ duration: 0.9, delay: 0.3, ease: [0.22, 1, 0.36, 1] }}>
          <DemoCard />
        </motion.div>
      </section>

      <section id="how" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-20 sm:px-8">
        <Reveal><p className="label mb-4">01 · How it works</p><h2 className="display max-w-3xl text-[clamp(2.4rem,6vw,4.6rem)] leading-[0.95]">From a name on a map to <em className="text-brand">a defensible number</em>, in four steps.</h2></Reveal>
        <div className="relative mt-14 grid gap-10 md:grid-cols-4">
          <div className="absolute left-0 right-0 top-[7px] hidden h-px bg-line md:block"><motion.div className="h-full bg-brand" initial={{ width: 0 }} whileInView={{ width: '100%' }} viewport={{ once: true }} transition={{ duration: 1.6, ease: 'easeInOut' }} /></div>
          {STEPS.map(([t, d], k) => (
            <Reveal key={t} delay={k * 0.1}>
              <span className="relative z-10 mb-5 block h-4 w-4 rounded-full border-2 border-brand bg-base" />
              <p className="font-mono text-[11px] tracking-[0.2em] text-brand">0{k + 1}</p>
              <h3 className="display mt-1 text-3xl">{t}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted">{d}</p>
            </Reveal>
          ))}
        </div>
      </section>

      <section id="features" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-20 sm:px-8">
        <Reveal><p className="label mb-4">02 · Features</p><h2 className="display text-[clamp(2.4rem,6vw,4.6rem)] leading-[0.95]">Built to be <em className="text-brand">checked</em>, not just trusted.</h2></Reveal>
        <div className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f, k) => (
            <Reveal key={f.t} delay={(k % 3) * 0.08}>
              <div className="card group h-full p-7 transition duration-300 hover:-translate-y-1 hover:border-brand/40">
                <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand/10 text-brand transition group-hover:bg-brand group-hover:text-white"><f.icon size={22} /></span>
                <h3 className="mt-5 text-lg font-semibold">{f.t}</h3>
                <p className="mt-2 text-sm leading-relaxed text-muted">{f.d}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </section>

      <section id="output" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-20 sm:px-8">
        <Reveal>
          <div className="card grid items-center gap-10 p-8 sm:p-12 lg:grid-cols-2">
            <div>
              <p className="label mb-4">03 · The deliverable</p>
              <h2 className="display text-[clamp(2.2rem,5vw,4rem)] leading-[0.95]">One workbook. <em className="text-brand">Every layout.</em></h2>
              <p className="mt-5 text-muted">Developer, project, launch details and size range, then plots sold in every quarter since 2007 and the price per sqft each quarter. Two audit sheets list every EC row and the source of every value.</p>
              <Link to="/app/new" className="btn btn-primary mt-8">Build yours <ArrowRight size={14} /></Link>
            </div>
            <div className="overflow-hidden rounded-2xl border border-line/70">
              <div className="grid grid-cols-6 text-center font-mono text-[10px]">
                {['Developer', 'Project', 'Units', 'Q1-24', 'Q2-24', 'Q3-24'].map((h) => <div key={h} className="bg-ink px-2 py-2 uppercase tracking-wider text-base">{h}</div>)}
                {[['Aura Dev', 'Aura Gardens', '201', '4', '9', '12'], ['Vgn Homes', 'West Field', '106', '-', '3', '5'], ['Sri Nagar', 'Narasimha', '537', '7', '8', '14']].flatMap((r, ri) => r.map((c, ci) => <div key={`${ri}-${ci}`} className={`border-t border-line/60 px-2 py-2.5 ${ri % 2 ? 'bg-brand/5' : ''}`}>{c}</div>))}
              </div>
            </div>
          </div>
        </Reveal>
      </section>

      <footer className="border-t border-line/60 py-10 text-center">
        <div className="mx-auto flex max-w-7xl flex-col items-center gap-4 px-4 sm:flex-row sm:justify-between sm:px-8">
          <Logo size={26} />
          <p className="flex items-center gap-2 text-xs text-muted"><Layers size={14} /> CAPTCHAs are always typed by a person. PlotWise never bypasses them.</p>
        </div>
      </footer>
    </div>
  )
}
