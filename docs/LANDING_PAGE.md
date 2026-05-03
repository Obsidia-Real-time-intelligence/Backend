# Obsidia Landing Page — Full Build Spec

Premium dark landing page in the style of lance.live, linear.app, anthropic.com.

---

## Table of Contents
1. [Design System](#1-design-system)
2. [Information Architecture](#2-information-architecture)
3. [Section-by-Section Copy](#3-section-by-section-copy)
4. [Component Reference (Magic UI / Aceternity)](#4-component-reference)
5. [Next.js Code Implementation](#5-nextjs-code-implementation)
6. [Framer No-Code Alternative](#6-framer-no-code-alternative)
7. [Deploy & Domain Setup](#7-deploy--domain-setup)
8. [Asset Checklist](#8-asset-checklist)

---

## 1. Design System

### Colors
```
--obsidian-black:    #0A0A0F   (primary background)
--deep-violet:       #1F0A36   (secondary background, gradients)
--brand-purple:      #6B21A8   (primary brand)
--accent-magenta:    #D946EF   (CTAs, highlights)
--electric-purple:   #A855F7   (links, hover)
--text-primary:      #FFFFFF
--text-secondary:    #9CA3AF
--text-muted:        #4B5563
--border:            #1F1F2E
```

### Typography
```
Headings:   Geist or Space Grotesk (700 weight)
Body:       Geist or Inter (400-500 weight)
Code/Data:  Geist Mono or JetBrains Mono
```

Sizes (rem):
- Hero headline: 5-7rem (responsive)
- Section heading: 3rem
- Body: 1.125rem
- Small: 0.875rem

### Spacing & Layout
- Max content width: 1200px
- Section padding: 8rem top/bottom (desktop), 4rem (mobile)
- Hero: 100vh (full viewport)
- Generous negative space — premium tech demands breathing room

### Visual Effects
- Subtle radial gradient on hero (purple glow from top-left)
- Animated grid background (Magic UI)
- Spotlight effect on hero text (Aceternity)
- Floating product mockup with subtle glow underneath
- Smooth fade-in on scroll for each section
- No drop shadows on cards — use subtle borders instead

---

## 2. Information Architecture

```
[NAV]            ← Logo only (left), CTA button (right)
[HERO]           ← Big claim + subhead + CTA + waitlist count
[PRODUCT]        ← One huge dashboard screenshot
[CAPABILITIES]   ← 4-card bento grid
[MANIFESTO]      ← Single bold paragraph
[STATS]          ← Numbers that prove credibility
[SOCIAL PROOF]   ← Built-on / partner logos
[FINAL CTA]      ← Email capture, second chance
[FOOTER]         ← Minimal links
```

Total: ~7 sections. Each one earns its scroll.

---

## 3. Section-by-Section Copy

### NAV
```
[Obsidia logo]                                   [Get Early Access]
```
Single button on the right. No mega-menu. No "About / Blog / Pricing" — premature.

---

### HERO

**Eyebrow (small, muted):**
```
Real-time market intelligence for the on-chain economy
```

**Headline (massive):**
```
See what the
market hides.
```

**Subheadline (1-2 lines, muted):**
```
Obsidia surfaces whale moves, liquidation cascades, and AI-driven signals
the moment they happen on Solana. You decide what to do with them.
```

**Primary CTA:**
```
[ Get Early Access → ]
```

**Trust line (under CTA, very small):**
```
Joined by 200+ traders this week  ·  Open source  ·  Made for Solana
```
(Update the number as the waitlist grows.)

**Background:**
- Pure black with subtle purple radial gradient from top-center
- Animated grid (Magic UI: AnimatedGridPattern)
- Faint floating particles (optional)

---

### PRODUCT (The Big Screenshot Section)

Just above the screenshot, small caption:
```
LIVE SIGNALS. HONEST DATA. OPEN SOURCE.
```

Below the screenshot, one line:
```
This is the dashboard. Nothing on it is fake.
```

The screenshot itself: your real dashboard, dark mode, captured at high res. Floating, slight 3D tilt, purple glow underneath, looks like it's hovering.

---

### CAPABILITIES (Bento Grid — 4 Cards)

Section heading:
```
Built for traders
who move with conviction.
```

Section subhead:
```
Four signals. One platform. Zero noise.
```

**Card 1 — Whale Tracking**
```
🐋  Whale Moves

The moment a million dollars in SOL leaves a CEX wallet,
you'll know. Labeled wallets. Smart-money flows. Real-time.
```

**Card 2 — Liquidation Cascades**
```
⚡  Liquidation Cascades

When forced selling starts, you're 30 seconds ahead.
Cluster detection. Severity scoring. Direction context.
```

**Card 3 — AI Market Recap**
```
🧠  AI Market Intelligence

Every morning at 9 AM IST, an LLM-generated brief on
overnight moves, upcoming catalysts, and signal confluence.
Your edge before the market opens.
```

**Card 4 — Open Backtester**
```
📊  Open Backtester

Test any strategy against six months of Solana data.
Realistic execution. No lookahead bias. Honest fees.
```

---

### MANIFESTO

Centered, large type, breathing room:

```
We don't tell you what to trade.

We surface what the market is doing.
You decide what to do about it.

No signal services. No alpha groups. No bullshit.

Just data, signals, and tools — built for traders
who'd rather think than follow.
```

---

### STATS (Number Section, Optional but Powerful)

Three big numbers in a row:

```
2,160                    84%                    0.14%
strategies               win rate on            real Jupiter Perps
backtested               our backtested         fee — what your
across 6 months          mean-reversion         strategy must beat
```

Small caption underneath:
```
All data is reproducible. All code is open source.
```

---

### SOCIAL PROOF

Heading (small, centered):
```
BUILT ON THE SOLANA STACK
```

Logos in a row (grayscale, subtle):
```
Solana · Jupiter · Helius · Phantom · Ranger · Superteam
```

(These represent infrastructure you use, not endorsements. Standard and fine.)

---

### FINAL CTA

Heading:
```
Ship faster than the market.
```

Subhead:
```
Join 200+ traders getting early access in the coming weeks.
```

Email field + button:
```
[your@email.com               ] [ Join Waitlist → ]
```

Small text below:
```
We'll never send you spam.
We'll only send you signals.
```

---

### FOOTER

Minimal — three columns or one row:

```
Obsidia                Product               Connect
Trading intelligence    Waitlist             X (formerly Twitter)
for the on-chain        Documentation        GitHub
economy.                Roadmap              Telegram

© 2026 Obsidia. Made for the on-chain era.
```

---

## 4. Component Reference

### Magic UI ([magicui.design](https://magicui.design))

| Section | Component | URL |
|---------|-----------|-----|
| Hero background grid | **Animated Grid Pattern** | /docs/components/animated-grid-pattern |
| Hero text glow | **Aurora Text** | /docs/components/aurora-text |
| Capabilities cards | **Bento Grid** | /docs/components/bento-grid |
| Stats numbers | **Number Ticker** | /docs/components/number-ticker |
| Social proof logos | **Marquee** | /docs/components/marquee |
| CTA hover | **Shimmer Button** | /docs/components/shimmer-button |
| Section dividers | **Separator** (shadcn) | - |

### Aceternity UI ([ui.aceternity.com](https://ui.aceternity.com))

| Section | Component |
|---------|-----------|
| Hero spotlight effect | **Spotlight** |
| Product screenshot float | **Macbook Scroll** or **3D Card** |
| Manifesto background | **Background Beams** |
| Smooth scroll fade-ins | **Tracing Beam** |

### shadcn/ui ([ui.shadcn.com](https://ui.shadcn.com))

For the email input + button, basic layout primitives:
- `Button`, `Input`, `Card`, `Separator`

---

## 5. Next.js Code Implementation

### Setup (10 minutes)
```bash
npx create-next-app@latest obsidia-landing --ts --tailwind --app
cd obsidia-landing
npx shadcn@latest init
npx shadcn@latest add button input card separator
```

Install Magic UI components via:
```bash
npx shadcn@latest add "https://magicui.design/r/animated-grid-pattern.json"
npx shadcn@latest add "https://magicui.design/r/aurora-text.json"
npx shadcn@latest add "https://magicui.design/r/bento-grid.json"
npx shadcn@latest add "https://magicui.design/r/number-ticker.json"
npx shadcn@latest add "https://magicui.design/r/marquee.json"
npx shadcn@latest add "https://magicui.design/r/shimmer-button.json"
```

Install Aceternity (manual copy — most are individual files):
- Spotlight: copy from [ui.aceternity.com/components/spotlight](https://ui.aceternity.com/components/spotlight)
- Background Beams: copy from [ui.aceternity.com/components/background-beams](https://ui.aceternity.com/components/background-beams)

### `tailwind.config.ts` Brand Tokens
```ts
theme: {
  extend: {
    colors: {
      'obsidian': '#0A0A0F',
      'deep-violet': '#1F0A36',
      'brand': '#6B21A8',
      'accent': '#D946EF',
      'electric': '#A855F7',
    },
    fontFamily: {
      sans: ['Geist', 'system-ui', 'sans-serif'],
      mono: ['Geist Mono', 'monospace'],
    },
  },
},
```

### `app/page.tsx` (Hero Section Starter)
```tsx
import { AnimatedGridPattern } from "@/components/magicui/animated-grid-pattern";
import { Spotlight } from "@/components/aceternity/spotlight";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export default function HomePage() {
  return (
    <main className="bg-obsidian text-white min-h-screen">
      {/* NAV */}
      <nav className="flex justify-between items-center px-8 py-6 max-w-7xl mx-auto">
        <div className="flex items-center gap-2">
          <img src="/logo.png" alt="Obsidia" className="h-8 w-8" />
          <span className="font-bold text-xl">Obsidia</span>
        </div>
        <Button variant="outline" className="border-electric/30 hover:border-electric">
          Get Early Access
        </Button>
      </nav>

      {/* HERO */}
      <section className="relative flex flex-col items-center justify-center min-h-[90vh] text-center px-4 overflow-hidden">
        <Spotlight className="-top-40 left-0 md:left-60 md:-top-20" fill="#6B21A8" />
        <AnimatedGridPattern
          className={cn(
            "[mask-image:radial-gradient(500px_circle_at_center,white,transparent)]",
            "absolute inset-0 -z-10 opacity-30"
          )}
        />

        <p className="text-sm uppercase tracking-widest text-gray-400 mb-6">
          Real-time market intelligence for the on-chain economy
        </p>

        <h1 className="text-6xl md:text-8xl font-bold leading-tight max-w-5xl mb-8">
          See what the
          <br />
          <span className="bg-gradient-to-r from-electric to-accent bg-clip-text text-transparent">
            market hides.
          </span>
        </h1>

        <p className="text-xl text-gray-400 max-w-2xl mb-10">
          Obsidia surfaces whale moves, liquidation cascades, and AI-driven
          signals the moment they happen on Solana. You decide what to do
          with them.
        </p>

        <Button size="lg" className="bg-gradient-to-r from-brand to-accent hover:opacity-90 px-8 py-6 text-lg">
          Get Early Access →
        </Button>

        <p className="text-xs text-gray-500 mt-6">
          Joined by 200+ traders this week · Open source · Made for Solana
        </p>
      </section>

      {/* TODO: Product screenshot, Capabilities bento, Manifesto, Stats, Social proof, Final CTA, Footer */}
    </main>
  );
}
```

### `app/layout.tsx` (Set Dark Mode + Fonts)
```tsx
import "./globals.css";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";

export const metadata = {
  title: "Obsidia — Trading intelligence for the on-chain economy",
  description: "See what the market hides. Real-time signals on Solana.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable} dark`}>
      <body className="bg-obsidian text-white antialiased">{children}</body>
    </html>
  );
}
```

### Email Capture Backend
Use one of:
- **Tally** (no code): embed iframe, captures to spreadsheet
- **Resend + Supabase**: API route writes to DB, sends welcome email
- **ConvertKit / Beehiiv**: full newsletter platform if planning content

For v1: Tally embed is fastest. Hook it up in 2 minutes.

---

## 6. Framer No-Code Alternative

If you don't want to code:

1. Go to [framer.com](https://framer.com) → New Project → Browse Templates
2. Search **"SaaS landing"** or **"AI startup"** — filter by dark theme
3. Recommended starting templates:
   - "Linear" (clean tech)
   - "Mercury" (premium dark)
   - "Glow" (gradient dark)
4. Use the section-by-section copy from §3 above
5. Replace placeholder images with your dashboard screenshot
6. Color theme: pure black + purple #6B21A8 + magenta #D946EF
7. Font: Geist or Space Grotesk
8. Connect Tally form for email capture
9. Deploy: Framer auto-publishes on subdomain (free) or custom domain ($15/yr)

**Time:** 2-4 hours for a polished version.

---

## 7. Deploy & Domain Setup

### Vercel (For Next.js)
```bash
npm i -g vercel
vercel
```
Auto-deploys to `obsidia-landing.vercel.app` in 60 seconds.

### Custom Domain
1. Buy `obsidia.fi` on [Cloudflare Registrar](https://www.cloudflare.com/products/registrar/) (~$30-40/yr at cost)
2. Vercel project → Settings → Domains → Add `obsidia.fi`
3. Vercel gives you 2 DNS records to add at Cloudflare
4. Add records, wait 5-10 minutes for propagation
5. SSL auto-provisions

### Solana Domain (Optional)
1. Buy `obsidia.sol` on [sns.id](https://sns.id) (~$20-30 one-time)
2. Use it for receiving USDC, on-chain identity, future SNS integration

---

## 8. Asset Checklist

Generate or have ready before launching the page:

- [ ] **Logo (Obsidia crystal)** — PNG with transparent background, 512×512
- [ ] **Logo wordmark** — PNG/SVG horizontal layout
- [ ] **Favicon** — 32×32 ICO or PNG (just the crystal)
- [ ] **Open Graph image** — 1200×630 PNG (for social sharing)
- [ ] **Hero dashboard screenshot** — 1920×1080 PNG, real dashboard, dark mode
- [ ] **Capability icons** — 4 PNGs or use emojis (🐋 ⚡ 🧠 📊)
- [ ] **Partner logos** — Solana, Jupiter, Helius, Phantom, Ranger, Superteam (grab from their press kits)

### Open Graph Tags (Critical for Twitter/Telegram)
```tsx
// In app/layout.tsx metadata:
{
  title: "Obsidia — Trading intelligence for the on-chain economy",
  description: "See what the market hides. Real-time signals on Solana.",
  openGraph: {
    title: "Obsidia",
    description: "See what the market hides.",
    images: ["/og-image.png"],
    url: "https://obsidia.fi",
  },
  twitter: {
    card: "summary_large_image",
    title: "Obsidia",
    description: "See what the market hides.",
    images: ["/og-image.png"],
  }
}
```

---

## Time Budget

| Task | Time |
|------|------|
| Buy domain + register | 15 min |
| Generate OG image + favicon | 30 min |
| Setup Next.js + shadcn + Magic UI | 30 min |
| Build hero section | 1 hour |
| Build remaining sections | 2-3 hours |
| Connect waitlist (Tally) | 15 min |
| Deploy + custom domain | 30 min |
| Test on mobile + desktop | 30 min |
| **Total (Next.js path)** | **5-6 hours** |
| **Total (Framer path)** | **2-4 hours** |

---

## Brand Voice (For Anything You Add Later)

| ✅ Sounds Right | ❌ Sounds Wrong |
|----------------|----------------|
| "See what the market hides." | "Empower your trading journey!" |
| "On-chain economy" | "Web3 ecosystem" |
| "Honest fees, real backtests." | "Industry-leading analytics solutions." |
| "We surface. You decide." | "Take your trading to the next level." |
| Geist Mono for technical claims | Curly cursive fonts ever |

If you can't say it on a Bloomberg terminal, don't say it on Obsidia.

---

*Last updated: April 20, 2026*
*Brand: Obsidia*
*Aesthetic: Dark obsidian + purple gradient · Minimal · Premium tech*
