import React from "react";
import ShiftRoster from "../../../shared/ShiftRoster.jsx";

export const ShiftsRosterView = ({ currentUser }) => <ShiftRoster currentUserId={currentUser?.employeeId} />;
