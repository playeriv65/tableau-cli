Prefer: tableau-cli analytics forecast

# tabdoc:forecast-toggle

## Use
Analysis > Forecast > Show Forecast.

## Arguments that worked
The recorded native command takes no arguments and toggles the active worksheet.
Tableau's menu action can fail to dispatch it. The grouped command runs its recorded registry id,
takes an explicit `enabled` boolean, and verifies the worksheet's new state.

## Preconditions
The worksheet must contain a view eligible for forecasting, such as a continuous
date on Columns and a measure on Rows. Other filters and calculations can also
make the native menu action unavailable.

## Traps
Raw execution can write an enabled specification without generating forecast values. The grouped command checks
for a Tableau-generated forecast value field and undoes the change if the worksheet did not produce a forecast.

## Example

    analytics forecast '{"enabled":true}' --sheet "Forecast"
