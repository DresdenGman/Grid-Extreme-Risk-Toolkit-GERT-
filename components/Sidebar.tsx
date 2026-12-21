'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Activity, LayoutDashboard, CloudLightning, LineChart, History, BookOpen, ArrowUpRight, Code2, MessageSquareText, Radio } from 'lucide-react';
import { clsx } from 'clsx';
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import type { ProductStatus } from '@/lib/types';

const navItems = [
  { name: 'Observatory', href: '/observatory', icon: Radio },
  { name: 'Historical Lab', href: '/history', icon: History },
  { name: 'Grid Notes', href: '/briefs/winter-load', icon: BookOpen },
  { name: 'Live Monitor', href: '/monitor', icon: LayoutDashboard },
  { name: 'Scenario Lab', href: '/scenario', icon: CloudLightning },
  { name: 'Benchmarks', href: '/benchmark', icon: LineChart },
  { name: 'Event Replay', href: '/events/polar-vortex', icon: History },
  { name: 'Methodology', href: '/about', icon: BookOpen },
  { name: 'Open Research', href: '/research', icon: Code2 },
  { name: 'Review & Reproduce', href: '/review', icon: BookOpen },
  { name: 'Community Evidence', href: '/community', icon: MessageSquareText },
];

export default function Sidebar() {
  const pathname = usePathname();
  const [status, setStatus] = useState<ProductStatus | null>(null);
  const [presentationMode, setPresentationMode] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setPresentationMode(new URLSearchParams(window.location.search).get('demo') === '1');
    api.status()
      .then((env) => {
        if (!cancelled) setStatus(env.data);
      })
      .catch((e) => console.warn('Product status check failed', e));
    return () => {
      cancelled = true;
    };
  }, []);

  const isHealthy = status?.status === 'operational';
  const isHistorical = pathname === '/history';
  const isHistoricalContent = isHistorical || pathname.startsWith('/briefs/');
  const modelLabel = status?.model_status === 'validated_production'
    ? 'VALIDATED'
    : status?.model_status === 'provisional_candidate'
      ? 'PROVISIONAL'
      : status?.model_status === 'rejected_candidate'
        ? 'REJECTED'
        : status
          ? 'GATED'
          : '—';

  return (
    <aside className="hidden h-full w-[276px] shrink-0 flex-col border-r border-[#141414] bg-[#e4e3e0] md:flex">
      <div className="flex shrink-0 items-center border-b border-[#141414] px-6 py-5">
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-3.5">
            <div className="grid h-10 w-10 place-items-center border border-[#141414] bg-[#141414] text-[#ff4d00] shadow-[4px_4px_0_#ff4d00]">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <span className="display-serif block text-xl text-[#141414]">GERT</span>
              <span className="technical-label text-[8px] text-[#6d6b66]">Grid Extreme Risk Toolkit</span>
            </div>
          </div>
          <div className="technical-label max-w-[226px] truncate text-[8px] text-[#6d6b66]">
            {presentationMode && !isHistoricalContent
              ? 'Model: gert.demo • Presentation'
              : isHistoricalContent ? 'Historical load • Interactive analysis'
              : status
              ? `Model: ${status.model_version} • ${modelLabel}`
              : 'Model: loading…'}
          </div>
        </div>
      </div>

      <nav className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 py-4">
        <div className="technical-label mb-3 px-3 text-[#87847e]">
          Decision workflow
        </div>
        {navItems.map((item) => {
          const isActive = item.href === '/' ? isHistorical : pathname.startsWith(item.href);
          const Icon = item.icon;
          
          return (
            <Link
              key={item.href}
              href={presentationMode && !['/observatory', '/history', '/review', '/community', '/briefs/winter-load'].includes(item.href) ? `${item.href}?demo=1` : item.href}
              className={clsx(
                "group flex items-center gap-3 border px-3 py-3 text-sm font-medium transition-all duration-200",
                isActive
                  ? "border-[#141414] bg-[#141414] text-[#e4e3e0] shadow-[4px_4px_0_#ff4d00]"
                  : "border-transparent text-[#5f5d58] hover:border-[#141414] hover:bg-[#d9d8d4] hover:text-[#141414]"
              )}
            >
              <Icon className={clsx("h-4 w-4", isActive ? "text-[#ff4d00]" : "text-[#87847e] group-hover:text-[#141414]")} />
              {item.name}
              {isActive && <ArrowUpRight className="ml-auto h-3.5 w-3.5 text-[#ff4d00]" />}
            </Link>
          );
        })}
      </nav>

      <div className="shrink-0 border-t border-[#141414] p-4">
        <a
          href="https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-"
          target="_blank"
          rel="noreferrer"
          className="technical-label mb-4 flex items-center justify-between border border-[#141414] px-4 py-3 text-[#141414] transition hover:bg-[#141414] hover:text-[#e4e3e0]"
        >
          Inspect source <ArrowUpRight className="h-3.5 w-3.5" />
        </a>
        <div className="border border-[#141414] bg-[#deddd9] p-4 shadow-[4px_4px_0_#141414]">
          <div className="mb-3 flex items-center gap-3">
          <div className="relative">
            <div className={`h-2 w-2 ${isHealthy ? 'signal-dot bg-[#ff4d00]' : 'bg-amber-500'}`}></div>
          </div>
          <div className="flex flex-1 items-center justify-between">
            <span className="technical-label text-[#6d6b66]">{isHistoricalContent ? 'Historical lab' : 'Forecast service'}</span>
            <span className={`technical-label ${isHealthy ? 'text-[#ff4d00]' : 'text-amber-700'}`}>
              {isHistoricalContent ? 'AVAILABLE' : status ? (presentationMode ? 'SIMULATED' : status.status.toUpperCase()) : 'CHECKING'}
            </span>
          </div>
          </div>
          <div className="grid grid-cols-2 gap-2 border-t border-black/20 pt-3 text-[10px]">
            <span className="text-[#87847e]">MODEL</span><span className="truncate text-right font-mono text-[#454545]">{modelLabel}</span>
            <span className="text-[#87847e]">ENV</span><span className="truncate text-right font-mono text-[#454545]">{status?.environment ?? '—'}</span>
          </div>
        </div>
      </div>
    </aside>
  );
}
