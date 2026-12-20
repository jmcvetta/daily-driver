/** View lookup and kind selection shared by the CLI renderers. */

function isPlainObject(value: unknown): value is Record<string, any> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function viewsOf(data: unknown, label: string): Record<string, any> {
  if (!isPlainObject(data) || !isPlainObject(data.views)) {
    throw new Error(`${label} LikeC4 export is missing its views dictionary`);
  }
  return data.views;
}

function ownView(
  views: Record<string, any>,
  viewId: string,
): Record<string, any> | null {
  if (!Object.prototype.hasOwnProperty.call(views, viewId)) {
    return null;
  }
  const view = views[viewId];
  if (!isPlainObject(view)) {
    throw new Error(`view '${viewId}' has an unsupported shape`);
  }
  if (typeof view._type !== "string" || view._type.length === 0) {
    throw new Error(`view '${viewId}' is missing its view type`);
  }
  if (view._type !== "element" && view._type !== "dynamic") {
    throw new Error(
      `view '${viewId}': unsupported view type '${view._type}'`,
    );
  }
  return view;
}

/**
 * selectView resolves the requested view across both model revisions and
 * rejects missing views, unexpected kind changes, and unsupported view types.
 * Structural views keep both sides; dynamic views select the result revision,
 * or the baseline when only the baseline defines the view.
 */
export function selectView(
  baselineData: unknown,
  resultData: unknown,
  viewId: string,
): Record<string, any> {
  const baselineView = ownView(
    viewsOf(baselineData, "baseline"),
    viewId,
  );
  const resultView = ownView(viewsOf(resultData, "result"), viewId);
  if (baselineView === null && resultView === null) {
    throw new Error(
      `view '${viewId}' was not found in either the baseline or result model`,
    );
  }
  const baselineType = baselineView?._type ?? null;
  const resultType = resultView?._type ?? null;
  if (
    baselineType !== null &&
    resultType !== null &&
    baselineType !== resultType
  ) {
    throw new Error(
      `view '${viewId}': view kind changed from '${baselineType}' to '${resultType}'`,
    );
  }
  const kind = resultType ?? baselineType;
  if (kind === "dynamic") {
    if (resultView !== null) {
      return {
        kind: "dynamic",
        data: resultData,
        view: resultView,
        viewId,
      };
    }
    return {
      kind: "dynamic",
      data: baselineData,
      view: baselineView,
      viewId,
    };
  }
  return {
    kind: "element",
    baselineData,
    resultData,
    baselineView,
    resultView,
    viewId,
  };
}
