/** Extract service records from supported Omp inventory envelopes or reject an incomplete listing. */
export function serviceInventory(result) {
	if (Array.isArray(result)) return result;
	const legacy = result?.processes ?? result?.services;
	if (Array.isArray(legacy)) return legacy;
	if (!Array.isArray(result?.reports) || result.reports.some(report => !Array.isArray(report?.units))) {
		throw new Error("Service lifecycle inventory is unavailable");
	}
	return result.reports.flatMap(report => report.units);
}
