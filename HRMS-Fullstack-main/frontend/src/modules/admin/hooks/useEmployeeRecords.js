import { useState } from "react";
import { useLiveRefresh } from "../../../hooks/useLiveData.js";
import { readEmployeeRecords, syncEmployeeRecordsFromApi } from "../services/employeeRecords";

/** The company's people, kept current when someone is added or changed on any page. */
export default function useEmployeeRecords() {
  const [records, setRecords] = useState(readEmployeeRecords);
  useLiveRefresh(() => syncEmployeeRecordsFromApi().then(setRecords), ["employees"]);
  return records;
}
