import type { CausePlace } from "../generated/contract";
import { Note } from "../patterns/fact-row";
import { Inline } from "../ui/stack";
import { FindTheCause } from "./find-the-cause";

/** Over a setting tab while Central can't tell about the Frame: what is set here waits, and where the cause is
 * stated. It names no layer: why is that layer's to say. */
export function FrameNotReached({ at, name }: { at: CausePlace | null; name: string }) {
  return (
    <Inline label="This Frame can't be reached">
      <Note live>Not applied yet: this Frame can&apos;t be reached.</Note>
      <FindTheCause at={at} name={name} />
    </Inline>
  );
}
