
;; Defined Parameters:

;; Contact Sets:
(sdegeo:define-contact-set "Gate_h" 4 (color:rgb 1 0 0 )"##" )
(sdegeo:define-contact-set "Drain_h" 4 (color:rgb 1 0 0 )"||" )
(sdegeo:define-contact-set "Source_h" 4 (color:rgb 1 0 0 )"==" )

;; Work Planes:
(sde:workplanes-init-scm-binding)

;; Defined ACIS Refinements:
(sde:refinement-init-scm-binding)
