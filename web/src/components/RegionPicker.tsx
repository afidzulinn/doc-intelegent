import { PointerEvent as ReactPointerEvent, useRef, useState } from "react";
import { RelativeBox } from "../api/regions";

interface Props {
  imageUrl: string;
  alt: string;
  box: RelativeBox | null;
  onChange: (box: RelativeBox) => void;
}

const MIN_SIDE = 0.006;

function clamp(value: number): number {
  return Math.min(Math.max(value, 0), 1);
}

/** A page image a person drags a rectangle on. Reports the rectangle as fractions of the image. */
export function RegionPicker({ imageUrl, alt, box, onChange }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const [start, setStart] = useState<[number, number] | null>(null);
  const [draft, setDraft] = useState<RelativeBox | null>(null);

  function pointAt(e: ReactPointerEvent): [number, number] {
    const rect = frame.current!.getBoundingClientRect();
    return [clamp((e.clientX - rect.left) / rect.width), clamp((e.clientY - rect.top) / rect.height)];
  }

  function boxFrom(a: [number, number], b: [number, number]): RelativeBox {
    return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
  }

  function onPointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const point = pointAt(e);
    setStart(point);
    setDraft([point[0], point[1], point[0], point[1]]);
  }

  function onPointerMove(e: ReactPointerEvent<HTMLDivElement>) {
    if (start) setDraft(boxFrom(start, pointAt(e)));
  }

  function onPointerUp(e: ReactPointerEvent<HTMLDivElement>) {
    if (!start) return;
    const done = boxFrom(start, pointAt(e));
    setStart(null);
    setDraft(null);
    if (done[2] - done[0] >= MIN_SIDE && done[3] - done[1] >= MIN_SIDE) onChange(done);
  }

  const shown = draft ?? box;

  return (
    <div
      ref={frame}
      className="region-picker"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => {
        setStart(null);
        setDraft(null);
      }}
    >
      <img src={imageUrl} alt={alt} draggable={false} />
      {shown && (
        <span
          className="region-box"
          data-drawing={draft ? "true" : "false"}
          style={{
            left: `${shown[0] * 100}%`,
            top: `${shown[1] * 100}%`,
            width: `${(shown[2] - shown[0]) * 100}%`,
            height: `${(shown[3] - shown[1]) * 100}%`,
          }}
        />
      )}
    </div>
  );
}
