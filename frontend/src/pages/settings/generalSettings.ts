import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../../api";

export interface GeneralSettings {
  scanTime: string;
  cacheTtlDays: number;
  throttleRate: number;
  addExclusion: boolean;
  authMethod: "forms" | "none";
  localBypass: boolean;
  allowedHosts: string[];
  subtitleRuleEnabled: boolean;
  subtitleRuleDays: number;
  mediaPathMappings: PathMapping[];
}

export interface PathMapping {
  jellyfinPrefix: string;
  localPrefix: string;
}

const KEY = ["settings", "general"];

export function useGeneralQuery() {
  return useQuery({ queryKey: KEY, queryFn: () => apiGet<GeneralSettings>("/settings/general") });
}

/** PUT replaces the whole body, so callers pass the full merged object. */
export function useSaveGeneral(onSaved: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: GeneralSettings) => apiSend<GeneralSettings>("PUT", "/settings/general", body),
    onSuccess: (saved) => {
      queryClient.setQueryData(KEY, saved);
      onSaved();
    },
  });
}
