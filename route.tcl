# vivado -mode batch -source route.tcl -tclargs PART CLOCK_PERIOD_NS ?CROSS_TERMS?
if {$argc < 2 || $argc > 3} {error "Pass FPGA part, clock period in ns, and optionally 0 or 1 for cross terms"}
set part [lindex $argv 0]
set period [lindex $argv 1]
set cross_terms 0
if {$argc == 3} {set cross_terms [lindex $argv 2]}
if {$cross_terms ni {0 1}} {error "CROSS_TERMS must be 0 or 1"}
file mkdir reports
read_verilog -sv dpd.sv
synth_design -top dpd -part $part -mode out_of_context -generic CROSS_TERMS=$cross_terms
create_clock -name core -period $period [get_ports clk]
opt_design
place_design
route_design
report_utilization -file reports/utilization.rpt
report_timing_summary -report_unconstrained -file reports/timing.rpt
report_power -file reports/power.rpt
write_checkpoint -force reports/dpd_routed.dcp
