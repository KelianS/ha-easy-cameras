Feature: Add a camera

  Background:
    Given Easy Cameras is installed
    And the Cameras page is in my menu

  Scenario: Found on the network
    When I add a camera
    Then my camera is in the list, by its name
    When I pick it, call it "Front door" and type its password
    Then I see its picture
    When I say it is the right one
    Then "Front door" is on the Cameras page
    And Home Assistant calls it "Front door"
    And its live video plays

  Scenario: A camera that does not announce itself
    When I add a camera
    Then the quiet camera is in the list, by its address

  Scenario: Not in the list
    When I type the address of my camera
    Then I am asked for its password

  Scenario: No camera at this address
    When I type the address of something else
    Then I am told that no camera answers there

  Scenario: Wrong password
    When I type a wrong password
    Then I am told that the password is refused
    And the camera refused the password only once
    And no camera is added

  Scenario: No picture
    When I type the password of a camera that gives no picture
    Then I am told that there is no picture
    And no camera is added

  Scenario: A camera that Home Assistant cannot read
    When I type the password of the quiet camera
    Then I am told that Home Assistant cannot read this camera
    And no camera is added

  Scenario: Not the right camera
    When I say it is not the right one
    Then I am back to the list
    And no camera is added

  Scenario: Stopping halfway
    When I close the window in front of the picture
    Then no camera is added

  Scenario: Home Assistant already has it
    Given Home Assistant already has my camera
    When I add the camera "Front door"
    Then "Front door" is on the Cameras page
    And Home Assistant has my camera only once

  Scenario: Remove it
    When I add the camera "Front door"
    And I remove "Front door"
    Then the Cameras page is empty
    And no camera is added

  Scenario: Remove one that Home Assistant already had
    Given Home Assistant already has my camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then the Cameras page is empty
    And Home Assistant has my camera only once

  Scenario: After a restart
    When I add the camera "Front door"
    And Home Assistant restarts
    Then "Front door" is on the Cameras page

  Scenario: Switched off
    When I add the camera "Front door"
    And I switch the camera off
    Then the Cameras page says that "Front door" does not answer, in place of its picture

  Scenario: Frigate comes later
    When I add the camera "Front door"
    Then the Cameras page says what Frigate is for
    When I connect Frigate to Home Assistant
    Then the Cameras page offers to record my cameras with Frigate
    When I accept, and choose people
    Then Frigate looks for people in the small picture of "Front door"

  Scenario: Frigate comes after the camera changed address
    When I add the camera "Front door"
    And I give Home Assistant the new address of the camera
    And I connect Frigate to Home Assistant
    And I record my cameras with Frigate
    Then Frigate looks for "Front door" at that address
