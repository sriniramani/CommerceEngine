import NextLink from "next/link";
import type { ComponentProps } from "react";

/** A plain file host can't answer Next's page preloading, so it is off. */
export default function Link(props: ComponentProps<typeof NextLink>) {
  return <NextLink {...props} prefetch={false} />;
}
