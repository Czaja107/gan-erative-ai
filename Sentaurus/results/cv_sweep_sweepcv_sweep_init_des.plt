DF-ISE text

Info {
  version   = 1.0
  type      = xyplot
  datasets  = [
    "time"
    "source OuterVoltage" "source InnerVoltage" "source QuasiFermiPotential" "source DisplacementCurrent" "source eCurrent"
    "source hCurrent" "source TotalCurrent" "source Charge" "gate OuterVoltage" "gate InnerVoltage"
    "gate QuasiFermiPotential" "gate DisplacementCurrent" "gate eCurrent" "gate hCurrent" "gate TotalCurrent"
    "gate Charge" "bulk OuterVoltage" "bulk InnerVoltage" "bulk QuasiFermiPotential" "bulk DisplacementCurrent"
    "bulk eCurrent" "bulk hCurrent" "bulk TotalCurrent" "bulk Charge" "drain OuterVoltage"
    "drain InnerVoltage" "drain QuasiFermiPotential" "drain DisplacementCurrent" "drain eCurrent" "drain hCurrent"
    "drain TotalCurrent" "drain Charge" "SimStats Restarts" "SimStats CumulativeRestarts" "SimStats Stepsize"
    "SimStats Rhs" "SimStats error" "SimStats Iterations" "SimStats CumulativeIterations" "SimStats AssemblyTime"
    "SimStats SolveTime" "SimStats TotalTime" "SimStats CumulativeAssemblyTime" "SimStats CumulativeSolveTime" "SimStats CumulativeTotalTime"
    "SimStats AssemblyTime_wall" "SimStats SolveTime_wall" "SimStats TotalTime_wall" "SimStats CumulativeAssemblyTime_wall" "SimStats CumulativeSolveTime_wall"
    "SimStats CumulativeTotalTime_wall" "SimStats PeakMemory" "SimStats AverageMemory" ]
  functions = [
    Time
    OuterVoltage InnerVoltage QuasiFermiPotential DisplacementCurrent eCurrent
    hCurrent TotalCurrent Charge OuterVoltage InnerVoltage
    QuasiFermiPotential DisplacementCurrent eCurrent hCurrent TotalCurrent
    Charge OuterVoltage InnerVoltage QuasiFermiPotential DisplacementCurrent
    eCurrent hCurrent TotalCurrent Charge OuterVoltage
    InnerVoltage QuasiFermiPotential DisplacementCurrent eCurrent hCurrent
    TotalCurrent Charge Restarts CumulativeRestarts Stepsize
    Rhs error Iterations CumulativeIterations AssemblyTime
    SolveTime TotalTime CumulativeAssemblyTime CumulativeSolveTime CumulativeTotalTime
    AssemblyTime_wall SolveTime_wall TotalTime_wall CumulativeAssemblyTime_wall CumulativeSolveTime_wall
    CumulativeTotalTime_wall PeakMemory AverageMemory ]
}

Data {
      1.00000000000000E+00
      0.00000000000000E+00  -2.48304227765208E-11   0.00000000000000E+00   3.27328753508131E-16  -2.19070710654843E-12
      5.94682372905927E-64  -2.19037977779492E-12  -4.76366666837936E-13  -3.00000000000000E+00  -3.00000000000000E+00
      0.00000000000000E+00   9.94782474712825E-16  -5.62219572125153E-25  -1.06162831585607E-13  -1.05168049111456E-13
      1.35126488737133E-13   0.00000000000000E+00   0.00000000000000E+00   0.00000000000000E+00  -6.77148328988408E-36
      2.92916864460409E-27   1.60438196268065E-24   1.60731113131848E-24  -8.11080819068823E-15   0.00000000000000E+00
     -2.77535812482030E-11   0.00000000000000E+00   3.27328754472036E-16  -2.19083383573509E-12   5.88105790628997E-64
     -2.19050650698062E-12   3.49350986291491E-13   0.00000000000000E+00   1.00000000000000E+00   1.00000000000000E-01
      8.53450809539591E+02   2.94860465445478E-01   7.00000000000000E+00   1.18000000000000E+02   9.51000000000000E+00
      1.12500000000000E+01   2.09500000000000E+01   1.41290000000000E+02   1.72240000000000E+02   3.16260000000000E+02
      1.89000000000000E+00   2.56000000000000E+00   4.50000000000000E+00   2.78800000000000E+01   3.78000000000000E+01
      6.65100000000000E+01   1.15100000000000E+03   4.70000000000000E+01
