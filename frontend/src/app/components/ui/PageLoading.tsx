import { Spinner } from "@paper-ui/components/loading";

export default function PageLoading() {
  return (
    <div className="flex h-[60vh] items-center justify-center bg-paper-bg">
      <Spinner variant="scribble" size="lg" color="ink">
        <Spinner.Label>Loading…</Spinner.Label>
      </Spinner>
    </div>
  );
}
