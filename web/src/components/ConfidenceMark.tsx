/** How sure the reader was about one value, in words and a three-step meter instead of a percentage. */

interface Props {
  /** 0 to 1, or null when there is no value to be sure about. */
  value: number | null;
}

const LEVELS = [
  { min: 0.95, steps: 3, label: "Yakin" },
  { min: 0.8, steps: 2, label: "Cukup yakin" },
  { min: 0, steps: 1, label: "Ragu" },
];

export function ConfidenceMark({ value }: Props) {
  if (value === null) return <span className="confidence confidence-none">-</span>;
  const level = LEVELS.find((l) => value >= l.min) ?? LEVELS[2];
  return (
    <span className="confidence" data-steps={level.steps} title={`Skor keyakinan mesin: ${Math.round(value * 100)}%`}>
      <span className="confidence-meter" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      {level.label}
    </span>
  );
}
