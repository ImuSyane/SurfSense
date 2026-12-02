import { Alert, AlertDescription } from "@/components/ui/alert"
import { CircleAlertIcon } from "@/components/ui/icons"
import { Skeleton } from "@/components/ui/skeleton"
import { SettingsSection } from "@/features/settings/settings-section"
import { intl } from "@/i18n/intl"

import { useEmbeddingIndex } from "./use-embedding-index"

/**
 * The search model, shown with live library indexing progress and vector counts.
 */
export function EmbeddingSettings() {
  const index = useEmbeddingIndex()
  const active = index.data?.active ?? null
  const stats = index.data?.stats ?? null

  const body = () => {
    if (index.isPending) return <Skeleton className="h-28 w-full" />
    if (index.error) {
      return (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertDescription>{index.error.message}</AlertDescription>
        </Alert>
      )
    }
    if (!active) return null

    const total = stats?.total_documents ?? 0
    const ready = stats?.ready_documents ?? 0
    const inFlight =
      (stats?.pending_documents ?? 0) + (stats?.processing_documents ?? 0)
    const failed = stats?.failed_documents ?? 0
    const vectors = stats?.indexed_vectors ?? 0
    const ratio = total > 0 ? Math.min(1, ready / total) : 1

    return (
      <div className="flex flex-col gap-5">
        <div className="flex flex-col gap-0.5">
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-medium">{active.name}</h3>
            <span className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
              {active.spec.source === "remote"
                ? intl.formatMessage({
                    id: "embedding_settings_source_remote_label",
                    defaultMessage: "Remote API",
                  })
                : intl.formatMessage({
                    id: "embedding_settings_source_local_label",
                    defaultMessage: "Local model",
                  })}
            </span>
          </div>
          {active.spec.identified !== "measured" ? (
            <p className="text-sm text-muted-foreground">
              {intl.formatMessage({
                id: "embedding_settings_untested_body",
                defaultMessage: "Not tested by SurfSense",
              })}
            </p>
          ) : null}
          <p className="text-sm text-muted-foreground">
            {intl.formatMessage(
              {
                id: "embedding_settings_width_body",
                defaultMessage: "Vector size: {dimension, number}",
              },
              { dimension: active.spec.dimension }
            )}
          </p>
        </div>

        {stats ? (
          <div className="flex flex-col gap-3 rounded-xl border border-border/70 bg-muted/30 p-4">
            <div className="flex items-center justify-between gap-4 text-xs">
              <span className="font-medium text-foreground">
                {intl.formatMessage(
                  {
                    id: "embedding_settings_progress_label",
                    defaultMessage:
                      "Indexing progress: {ready, number} / {total, number} documents",
                  },
                  { ready, total }
                )}
              </span>
              <span className="tabular-nums text-muted-foreground">
                {intl.formatNumber(ratio, { style: "percent" })}
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary transition-all duration-300"
                style={{ width: `${Math.round(ratio * 100)}%` }}
              />
            </div>
            <div className="grid grid-cols-2 gap-3 pt-1 sm:grid-cols-4">
              <div className="flex flex-col gap-0.5 rounded-lg bg-background/70 px-3 py-2">
                <span className="text-xs text-muted-foreground">
                  {intl.formatMessage({
                    id: "embedding_settings_ready_label",
                    defaultMessage: "Ready",
                  })}
                </span>
                <span className="text-sm font-semibold tabular-nums">
                  {intl.formatNumber(ready)}
                </span>
              </div>
              <div className="flex flex-col gap-0.5 rounded-lg bg-background/70 px-3 py-2">
                <span className="text-xs text-muted-foreground">
                  {intl.formatMessage({
                    id: "embedding_settings_queued_label",
                    defaultMessage: "In queue",
                  })}
                </span>
                <span className="text-sm font-semibold tabular-nums">
                  {intl.formatNumber(inFlight)}
                </span>
              </div>
              <div className="flex flex-col gap-0.5 rounded-lg bg-background/70 px-3 py-2">
                <span className="text-xs text-muted-foreground">
                  {intl.formatMessage({
                    id: "embedding_settings_failed_label",
                    defaultMessage: "Failed",
                  })}
                </span>
                <span className="text-sm font-semibold tabular-nums">
                  {intl.formatNumber(failed)}
                </span>
              </div>
              <div className="flex flex-col gap-0.5 rounded-lg bg-background/70 px-3 py-2">
                <span className="text-xs text-muted-foreground">
                  {intl.formatMessage({
                    id: "embedding_settings_vectors_label",
                    defaultMessage: "Vectors",
                  })}
                </span>
                <span className="text-sm font-semibold tabular-nums">
                  {intl.formatNumber(vectors)}
                </span>
              </div>
            </div>
          </div>
        ) : null}

        <Alert variant="secondary">
          <CircleAlertIcon />
          <AlertDescription>
            {intl.formatMessage({
              id: "embedding_settings_fixed_body",
              defaultMessage:
                "Chosen during onboarding setup and used for every document, so it can’t be changed.",
            })}
          </AlertDescription>
        </Alert>
      </div>
    )
  }

  return (
    <SettingsSection
      title={intl.formatMessage({
        id: "embedding_settings_title",
        defaultMessage: "Embedding",
      })}
      description={intl.formatMessage({
        id: "embedding_settings_body",
        defaultMessage:
          "The model that turns your documents into something search can compare.",
      })}
    >
      {body()}
    </SettingsSection>
  )
}
