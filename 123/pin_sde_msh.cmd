Title "Untitled"

Controls {
}

IOControls {
	EnableSections
}

Definitions {
	Constant "Phosphorus_cha_1" {
		Species = "PhosphorusActiveConcentration"
		Value = 1e+20
	}
	Refinement "Si_Mesh1" {
		MaxElementSize = ( 0.0005 0.0005 )
		MinElementSize = ( 0.00025 0.00025 )
	}
	Refinement "Si_Mesh2" {
		MaxElementSize = ( 0.0005 0.005 )
		MinElementSize = ( 0.00025 0.0025 )
	}
	Refinement "Si_Mesh3" {
		MaxElementSize = ( 0.0005 0.005 )
		MinElementSize = ( 0.00025 0.0025 )
	}
	Refinement "Si_Mesh4" {
		MaxElementSize = ( 0.0005 0.005 )
		MinElementSize = ( 0.00025 0.0025 )
	}
}

Placements {
	Constant "Phosphorus_cha_1_DP" {
		Reference = "Phosphorus_cha_1"
		EvaluateWindow {
			Element = region ["Channel1"]
		}
	}
	Refinement "Si_Mesh_PL1" {
		Reference = "Si_Mesh1"
		RefineWindow = material ["Silicon"]
	}
	Refinement "Si_Mesh_PL2" {
		Reference = "Si_Mesh2"
		RefineWindow = material ["HfO2"]
	}
	Refinement "Si_Mesh_PL3" {
		Reference = "Si_Mesh3"
		RefineWindow = material ["Gold"]
	}
	Refinement "Si_Mesh_PL4" {
		Reference = "Si_Mesh4"
		RefineWindow = material ["Titanium"]
	}
}

