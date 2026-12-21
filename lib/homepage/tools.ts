export interface ToolEntry {
  href: string;
  name: string;
  description: string;
}

export interface ToolGroup {
  id: string;
  label: string;
  entries: ToolEntry[];
}

/**
 * Every page under app/(studio). Descriptions follow what those pages do.
 * A new studio route must be added here or the homepage test fails.
 */
export const toolIndex: ToolGroup[] = [
  {
    id: 'decision-tools',
    label: 'Decision tools',
    entries: [
      {
        href: '/monitor',
        name: 'Live Monitor',
        description:
          'Shows ERCOT weather and grid context when a source is available. The next-hour risk score stays empty while prediction is gated.',
      },
      {
        href: '/scenario',
        name: 'Scenario Lab',
        description:
          'Sends a perturbed weather case to the scenario endpoint. That endpoint stays gated until a model is validated, and the page says so.',
      },
      {
        href: '/events/polar-vortex',
        name: 'Event Replay',
        description:
          'Steps through a labeled educational reconstruction of a polar-vortex trace. The page states it is not an official historical record.',
      },
      {
        href: '/observatory',
        name: 'Observatory',
        description:
          'Reads the prospective forecast ledger: ERCOT\'s seven-day forecast, GERT\'s calibrated tail on top of it, reserve-margin odds, gates judged by confidence sequences, the arena leaderboard and hindcast replays. Every gate stays undecided until enough hours are observed.',
      },
    ],
  },
  {
    id: 'data-history',
    label: 'Data and history',
    entries: [
      {
        href: '/history',
        name: 'Historical Lab',
        description:
          'A deterministic teaching exercise over three deliberately chosen 72-hour windows of recorded ERCOT load. Capacity and a uniform reduction are assumptions. It is not a validated forecast or a representative backtest.',
      },
      {
        href: '/dashboard',
        name: 'Dashboard',
        description: 'Redirects to the Historical Lab. This address is not a separate forecast or operations view.',
      },
    ],
  },
  {
    id: 'research-briefs',
    label: 'Research and briefs',
    entries: [
      {
        href: '/briefs',
        name: 'Grid notes',
        description:
          'Two short readings: 72 recorded ERCOT hours from February 2021, and an invented same-meter counterexample. Neither adds a forecast.',
      },
      {
        href: '/briefs/winter-load',
        name: 'Grid Notes',
        description:
          'A short note on the February 2021 curve: recorded use can fall when customers are disconnected, so the measurement is not unmet demand.',
      },
      {
        href: '/briefs/same-meter',
        name: 'Same meter, two worlds',
        description:
          'A five-minute invented counterexample where two situations share a meter reading and differ in unmet demand. Not historical data.',
      },
      {
        href: '/benchmark',
        name: 'Benchmarks',
        description:
          'Publishes the rejected candidate’s gates, skill, and calibration from the v1.4 evidence file. The production backtest stays locked.',
      },
      {
        href: '/review',
        name: 'Review & Reproduce',
        description:
          'A guided check of the historical cases: recompute a row, download the report, and leave a public note if you choose.',
      },
      {
        href: '/community',
        name: 'Community Evidence',
        description:
          'Shows what reviewers have published and which criticisms are still open. Private replies stay off this page.',
      },
    ],
  },
  {
    id: 'project',
    label: 'Project',
    entries: [
      {
        href: '/about',
        name: 'Methods',
        description:
          'Gates and thresholds, how the published Wilson intervals are used, data sources, and the rule that missing hours are excluded rather than imputed.',
      },
      {
        href: '/changelog',
        name: 'Version',
        description: 'The software version and the changelog entries already in the repository, with the citation DOIs.',
      },
      {
        href: '/research',
        name: 'Open Research',
        description: 'Points to the public source, the evidence page, and a way to challenge an assumption in the open.',
      },
    ],
  },
];

export function toolEntries(): ToolEntry[] {
  return toolIndex.flatMap((group) => group.entries);
}

export function toolHrefs(): string[] {
  return toolEntries().map((entry) => entry.href).sort();
}
