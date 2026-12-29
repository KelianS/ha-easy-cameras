Feature: Recognise a camera, and what turns it

  Background:
    Given Easy Cameras is installed
    And the Cameras page is in my menu

  Scenario: A V380 camera is recognised
    When I add a camera
    Then my V380 camera is in the list, named a V380 camera

  Scenario: A camera that listens where a V380 does, and is not one
    When I add a camera that is not a V380, with the same port open
    Then it is added as before, with its own arrows

  Scenario: A V380 camera, with V380 Local
    Given V380 Local is installed
    When I add the camera "Front door", a V380
    Then V380 Local has it too, with the same account
    When I press the left arrow in its view
    Then V380 Local turns it left, one step

  Scenario: A V380 camera that V380 Local already has
    Given V380 Local already has my camera
    When I add the camera "Front door", a V380
    Then the arrows of its view go through V380 Local
    And V380 Local has it only once

  Scenario: A V380 camera, without V380 Local
    When I add the camera "Front door", a V380
    Then its live video plays, and it has no arrows in its view
    And I am told to install V380 Local to turn it, one press away
    When I install V380 Local
    Then the arrows of its view go through V380 Local

  Scenario: A V380 camera added before Easy Cameras recognised them
    Given V380 Local already has my camera
    And an older Easy Cameras added it as "Front door"
    Then the arrows of its view go through V380 Local

  Scenario: Remove a V380 camera
    Given V380 Local is installed
    When I add the camera "Front door", a V380
    And I remove "Front door"
    Then V380 Local no longer has it

  Scenario: Remove one that V380 Local already had
    Given V380 Local already has my camera
    When I add the camera "Front door", a V380
    And I remove "Front door"
    Then V380 Local still has it

  Scenario: A V380 camera whose password V380 Local refuses
    Given V380 Local is installed
    When I add the camera "Front door", a V380 that refuses this password
    Then its live video plays, and it has no arrows in its view
    And I am told that it refused the password, and to add it in V380 Local myself
    And the camera refused the password only once

  Scenario: Taken out of V380 Local
    Given V380 Local is installed
    When I add the camera "Front door", a V380
    And I remove it from V380 Local
    Then it has no arrows in its view
    And V380 Local does not get it back
