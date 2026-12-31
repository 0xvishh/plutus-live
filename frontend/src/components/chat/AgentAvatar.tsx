import { BrandMark } from "@/components/common/BrandMark";

// 20px, nudged down a hair so the mark sits on the cap-height of the first
// line of the reply rather than floating above it.
export function AgentAvatar() {
  return (
    <div className="mt-[3px] h-5 w-5 shrink-0" aria-hidden="true">
      <BrandMark className="h-5 w-5" />
    </div>
  );
}
