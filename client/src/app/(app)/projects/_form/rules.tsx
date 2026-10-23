"use client";

import { createContext, useContext } from "react";

import type { ProjectRules } from "@/lib/api";

// What the API says a project can hold (GET /project-rules), for every part of the form.
const RulesContext = createContext<ProjectRules | null>(null);

export const RulesProvider = RulesContext.Provider;

export function useRules(): ProjectRules {
  const rules = useContext(RulesContext);
  if (!rules) throw new Error("useRules needs a RulesProvider around it");
  return rules;
}
