# project name
name g_copland_3005385_0.tmp
# execution graph
job 65 -d "1"  -post { extract_vars "$nodedir" n65_des.out 65 }  -o n65_des "sdevice pp65_des.cmd"
job 1   -post { extract_vars "$nodedir" n1_dvs.out 1 }  -o n1_dvs "sde -e -l n1_dvs.cmd"
job 51 -d "1"  -post { extract_vars "$nodedir" n51_des.out 51 }  -o n51_des "sdevice pp51_des.cmd"
job 14 -d "1"  -post { extract_vars "$nodedir" n14_des.out 14 }  -o n14_des "sdevice pp14_des.cmd"
job 58 -d "1"  -post { extract_vars "$nodedir" n58_des.out 58 }  -o n58_des "sdevice pp58_des.cmd"
check sde_dvs.cmd 1770506659
check sde_dvs.bnd 1768498535
check sde_epi.csv 1768498543
check sdevice_des.cmd 1770175647
check sdevice.par 1769028425
check global_tooldb 1748002656
check gtree.dat 1770506702
check ./Oxide.par 1748001794
check ./Tungsten.par 1748001794
check ./Titanium.par 1770506835
check ./Gold.par 1748006897
check ./Metal.par 1770138871
check ./HfO2.par 1770311112
check ./Silicon.par 1748001794
# included files
file sdevice.par included ./Oxide.par
file sdevice.par included ./Tungsten.par
file sdevice.par included ./Titanium.par
file sdevice.par included ./Gold.par
file sdevice.par included ./Metal.par
file sdevice.par included ./HfO2.par
file sdevice.par included ./Silicon.par
