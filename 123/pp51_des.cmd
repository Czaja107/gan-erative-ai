File {
	grid    = "n1_msh.tdr"
	current	= "n51_des.plt"
	plot    = "n51_des.tdr"
	output  = "n51_des.log"
        param   = "pp51_des.par"
}
Electrode {	  
	{ name="Drain_h"  voltage=0.0  Resistor= 278 #offset Vd(easy for Id Vg
        }  
	
        { name="Source_h"  voltage=0.0 Resistor= 278
        }  
	
	{name="Gate_h" voltage=-0.5 barrier=0 #Builtin poten-> threshold voltage		
        } 
       
}


Physics {
        Mobility ( 
                DopingDep 
		Enormal 
		HighFieldSaturation
		)
        Recombination (
		SRH(DopingDep) 
		Band2Band(Model=Nonlocalpath1)
		)
        EffectiveIntrinsicDensity(oldSlotboom)

}


Physics (MaterialInterface="Silicon/HfO2") {

  Traps (
    (hNeutral Uniform fromCondBand
      EnergyMid=0.4 EnergySig=0.7 Conc=0
      eJfactor=0 TrapVolume=1e-10
      eXsection=1e-15 hXsection=1e-15
      HuangRhys=3 PhononEnergy=0.06
  )

*  (FixedCharge Conc=1e13)
  )

}

*Physics (MaterialInterface = "Silicon/HfO2"){
*Traps (hNeutral Uniform fromCondBand EnergyMid = 0.4 EnergySig=0.7 Conc=0
*eJfactor = 0 TrapVolume=1e-10 eXsection=1e-15 hXsection=1e-15 HuangRhys=3 PhononEnergy=0.06)
*FixedCharge (Conc=2e16)
*}

*Physics (Material="Silicon") {
*  Traps (
*    (Acceptor Level fromCondBand
*      Conc=4839000000000000.0 EnergyMid=0.3
*      eXsection=9.5e-15 hXsection=9.5e-14)
*
*    (Acceptor Level fromCondBand
*      Conc=2700000000000000.0 EnergyMid=0.3
*      eXsection=5e-15 hXsection=5e-14)
*
*    (Donor Level fromValBand
*      Conc=2700000000000000.0 EnergyMid=0.3
*      eXsection=3.23e-14 hXsection=3.23e-15)
*  )
*}

*Physics (material="Silicon") {
*Traps (Acceptor Level fromCondBand Conc=4839000000000000.0 EnergyMid=0.3 eXsection=9.5e-15 *hXsection=9.5e-14)
*Acceptor Level fromCondBand Conc=2700000000000000.0 EnergyMid=0.3 eXsection=5e-15 hXsection=5e-14)
*Donor Level fromValBand Conc=2700000000000000.0 EnergyMid=0.3 eXsection=3.23e-13 *hXsection=3.23e-14)
*}

Plot {
  eDensity hDensity
  eCurrent hCurrent
  ElectricField
  eQuasiFermi hQuasiFermi
  Potential Doping SpaceCharge
  SRH Auger
  AvalancheGeneration
  eMobility hMobility
  DonorConcentration AcceptorConcentration
  Doping
  eVelocity hVelocity
  BandGap
  ConductionBandEnergy   ValenceBandGap
  Band2BandGeneration   eBand2BandGeneration  hBand2BandGeneration
  eQuasiFermi    hQuasiFermi
}

CurrentPlot{
	ElectricField/Vector((0,0.0001))
	ElectrostaticPotential((0,0.0001))
	ElectricField/Vector((0.005,0.0001))
	ElectrostaticPotential((0.005,0.0001))
	ElectricField/Vector((-0.005,0.0001))
	ElectrostaticPotential((-0.005,0.0001))

}

Math {
	Extrapolate		*Used for the quasistationary solution.
	Derivatives		*Turns on Mobility analytical derivatives.
	AvalDerivatives		*Turns on Avalanche analytical derivatives.
	RelErrControl		*Switches absolute error to ErReff parameter.
	Iterations=25		*Max. number of steps without solution. #possible divergence
	Notdamped=100		*Number of iteration RHS-norm can increase.
        NewDiscretization
}

Math 
{
	-CheckUndefinedModels}



Solve {
     	poisson
    	coupled {poisson electron hole}


	quasistationary ( InitialStep=0.01
        	MaxStep=0.02 Minstep=1e-6
        	Goal {name="Drain_h" voltage=1} ) 
		{
           	coupled {poisson electron hole }
		}
    

 	poisson
    	coupled {poisson electron hole}

	NewCurrentFile="IdVg_"
	quasistationary ( InitialStep=0.01 #[0.007 ++]
        	MaxStep=0.02 Minstep=1e-6
        	Goal {name="Gate_h" voltage=2} ) 
		{
           	coupled {poisson electron hole }
		CurrentPlot( Time=(Range=(0 1) Intervals= 200)  )
}
}


